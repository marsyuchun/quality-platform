"""Request-scoped connections and shared SQL helpers for MySQL and local SQLite."""

from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
import json
import logging
import os
from pathlib import Path
from queue import Empty, LifoQueue
import re
import sqlite3
import time
import uuid

from flask import current_app, g, has_request_context, request
import pymysql
from pymysql.constants.SERVER_STATUS import SERVER_STATUS_IN_TRANS

from . import schema_v25 as v25, schema_v26 as v26, schema_v27 as v27
from .schema_v25 import V25_COLUMNS

SQL_DIR = Path(__file__).resolve().parents[2] / "database"
SCHEMA_VERSION = "27"
V24_COLUMNS = {
    "qd_business_line": "id department_id name name_key revision",
    "qd_api_environment": ("id business_line_id name name_key base_url timeout_ms variables_json "
                           "revision created_by updated_at service_configs_json"),
    "qd_business_service": "id business_line_id name name_key revision",
    "qd_api_case": "id business_line_id name name_key active_version_no revision created_by updated_at",
    "qd_api_case_version": ("case_id version_no service_id template_json stage author_id review_log_json "
                            "created_at updated_at published_at"),
    "qd_api_scene": "id business_line_id name name_key case_ids_json revision created_by updated_at",
    "qd_api_report": ("id request_id department_id business_line_id scene_id environment_id scene_revision "
                      "environment_revision run_order actor_id state case_count passed_count snapshot_json "
                      "started_at finished_at expires_at"),
}
V24_INDEXES = {
    ("qd_api_environment", "idx_api_environment_creator"): "created_by",
    ("qd_api_case", "idx_api_case_creator"): "created_by",
    ("qd_api_case", "idx_api_case_line_time"): "business_line_id updated_at id",
    ("qd_api_case_version", "idx_api_version_service"): "service_id case_id",
    ("qd_api_case_version", "idx_api_version_author"): "author_id",
    ("qd_api_case_version", "idx_api_version_stage"): "case_id stage",
    ("qd_api_scene", "idx_api_scene_creator"): "created_by",
    ("qd_api_scene", "idx_api_scene_line_time"): "business_line_id updated_at id",
    ("qd_api_report", "idx_api_report_department_time"): "department_id business_line_id started_at run_order",
    ("qd_api_report", "idx_api_report_line"): "business_line_id",
    ("qd_api_report", "idx_api_report_environment"): "environment_id started_at run_order",
    ("qd_api_report", "idx_api_report_latest"): "scene_id environment_id scene_revision environment_revision run_order",
}
V24_UNIQUE_KEYS = {
    ("qd_business_line", "department_id name_key"),
    ("qd_api_environment", "business_line_id name_key"),
    ("qd_business_service", "business_line_id name_key"),
    ("qd_api_case", "business_line_id name_key"),
    ("qd_api_scene", "business_line_id name_key"),
    ("qd_api_report", "id"),
    ("qd_api_report", "actor_id request_id"),
}
V24_NULLABLE = {
    ("qd_api_case", "active_version_no"), ("qd_api_case_version", "published_at"),
    ("qd_api_report", "scene_id"), ("qd_api_report", "environment_id"),
    ("qd_api_report", "passed_count"), ("qd_api_report", "finished_at"),
}
V24_REFERENCES = {
    "department_id": "qd_department", "business_line_id": "qd_business_line",
    "created_by": "qd_user", "actor_id": "qd_user", "author_id": "qd_user",
    "case_id": "qd_api_case", "service_id": "qd_business_service",
    "scene_id": "qd_api_scene", "environment_id": "qd_api_environment",
}
BEIJING = timezone(timedelta(hours=8))
sqlite3.register_converter("DATETIME", lambda value: datetime.fromisoformat(value.decode()))
sqlite3.register_converter("DATE", lambda value: date.fromisoformat(value.decode()))


class Problem(Exception):
    def __init__(self, status, message, code=None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.code = code or {
            400: "INVALID_INPUT", 401: "UNAUTHENTICATED", 403: "ACCESS_DENIED",
            404: "NOT_FOUND", 409: "CONFLICT",
        }.get(status, "REQUEST_FAILED")


class IntegrityError(Exception):
    """A unique or foreign-key constraint rejected the operation."""


def uid():
    return str(uuid.uuid4())


def now():
    """DATETIME stores Beijing wall time without an offset or fractional seconds."""
    return datetime.now(BEIJING).replace(tzinfo=None, microsecond=0)


def api_value(value):
    # Keep the existing Vue and Feishu wire format independent of the SQL type.
    if isinstance(value, datetime):
        return int(value.replace(tzinfo=BEIJING).timestamp()) * 1000
    return value.isoformat() if isinstance(value, date) else value


def camel(row):
    return {
        re.sub(r"_([a-z])", lambda match: match[1].upper(), key):
        api_value(value)
        for key, value in row.items()
    }


def is_mysql():
    return current_app.config["DB_MODE"] == "database"


def for_update(sql):
    return sql + " FOR UPDATE" if is_mysql() else sql


_log = logging.getLogger(__name__)
_MAX_IDLE_SECONDS = 120


@contextmanager
def timed_db_operation(stage):
    """Only log named stages, never query arguments or session contents."""
    start = time.monotonic()
    try:
        yield
    finally:
        elapsed = time.monotonic() - start
        if elapsed >= 1:
            _log.warning("Slow DB operation stage=%s elapsed_ms=%.0f", stage, elapsed * 1000)


def _connect_mysql(options):
    # TCP connect_timeout alone does not bound the handshake, COM_PING or SQL I/O.
    settings = {"read_timeout": 60, "write_timeout": 10, **options}
    with timed_db_operation("connect"):
        return pymysql.connect(**settings, autocommit=True, init_command="SET SESSION time_zone = '+08:00'",
                               cursorclass=pymysql.cursors.DictCursor)


def _local_json_length(value):
    # SQLite has json_array_length but not MySQL's one-argument JSON_LENGTH.
    if value is None:
        return None
    item = json.loads(value)
    return len(item) if isinstance(item, (list, dict)) else 1


class _MySQLPool:
    """One slot per lease, including connections being established. Never retry a query."""
    def __init__(self, options, *, maxsize=10, wait=5):
        self.options = dict(options)
        self.wait = wait
        self.slots = LifoQueue(maxsize=maxsize)
        for _ in range(self.slots.maxsize):
            self.slots.put_nowait(None)

    def acquire(self):
        try:
            with timed_db_operation("pool_wait"):
                idle = self.slots.get(timeout=self.wait)
        except Empty:
            raise pymysql.OperationalError("等待可用数据库连接超时") from None
        try:
            if idle is not None:
                db, returned_at = idle
                # A half-open socket can look healthy locally long after the network
                # dropped it. Reconnect only before handing a lease to the caller.
                if time.monotonic() - returned_at < _MAX_IDLE_SECONDS:
                    try:
                        with timed_db_operation("ping"):
                            db.ping(reconnect=False)
                        return db
                    except (pymysql.MySQLError, OSError):
                        _log.warning("MySQL ping failed, replacing idle connection")
                if db.open:
                    db.close()
            return _connect_mysql(self.options)
        except BaseException:
            self.slots.put_nowait(None)
            raise

    def release(self, db, discard):
        idle = None
        try:
            if db.open:
                if discard or not db.get_autocommit() or db.server_status & SERVER_STATUS_IN_TRANS:
                    db.close()  # Closing also rolls back any unfinished transaction.
                else:
                    idle = (db, time.monotonic())
        finally:
            self.slots.put_nowait(idle)


def connection():
    if "db" not in g:
        if is_mysql():
            options = current_app.config["MYSQL"]
            if current_app.testing:
                g.db = _connect_mysql(options)
            else:
                # Never borrow a socket inherited from another process or app.
                key = f"qa_mysql_pool_{os.getpid()}"
                # SessionStore opens before Flask matches the route. Use the path
                # and keep short I/O timeouts off export and reporting connections.
                refresh = has_request_context() and request.path == "/api/auth/me"
                if refresh:
                    key += "_identity"
                    options = dict(options, connect_timeout=3, read_timeout=6, write_timeout=3)
                pools = current_app.extensions
                if key not in pools:
                    pools.setdefault(key, _MySQLPool(options, maxsize=2, wait=2) if refresh else _MySQLPool(options))
                pool = pools[key]
                if pool.options != options:
                    raise RuntimeError("MySQL 配置已变更，请重启后端")
                g.db = pool.acquire()
                g.db_pool = pool
        else:
            filename = Path(current_app.config["RUNTIME_DIR"]) / "data" / "qa-diamond.sqlite3"
            filename.parent.mkdir(exist_ok=True, parents=True)
            db = sqlite3.connect(filename, isolation_level=None, timeout=15, detect_types=sqlite3.PARSE_DECLTYPES)
            db.row_factory = sqlite3.Row
            db.create_function("JSON_LENGTH", 1, _local_json_length, deterministic=True)
            db.execute("PRAGMA foreign_keys=ON")
            g.db = db
    return g.db


def close_connection(_error):
    db = g.pop("db", None)
    pool = g.pop("db_pool", None)
    failed = g.pop("db_failed", False)
    if pool is not None:
        pool.release(db, failed or _error is not None)
    elif db:
        db.close()


@contextmanager
def transaction():
    db = connection()
    if is_mysql():
        try:
            db.begin()
        except pymysql.MySQLError:
            g.db_failed = True
            raise
    else:
        db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.commit()
    except BaseException:
        if is_mysql():
            g.db_failed = True
            if db.open:
                try:
                    db.rollback()
                except pymysql.MySQLError:
                    _log.warning("MySQL rollback failed, discarding connection")
        else:
            db.rollback()
        raise


@contextmanager
def _query(sql, args):
    cursor = connection().cursor()
    try:
        if args:
            if is_mysql():
                sql = sql.replace("%", "%%").replace("?", "%s")
            else:
                args = tuple(v.isoformat(" ") if isinstance(v, datetime) else v for v in args)
            cursor.execute(sql, args)
        else:
            cursor.execute(sql)
        yield cursor
    except (sqlite3.IntegrityError, pymysql.IntegrityError) as exc:
        raise IntegrityError from exc
    except pymysql.MySQLError:
        g.db_failed = True
        raise
    finally:
        cursor.close()


def execute(sql, *args):
    with _query(sql, args) as cursor:
        return cursor.rowcount


def rows(sql, *args):
    with _query(sql, args) as cursor:
        return [dict(row) for row in cursor.fetchall()]


def one(sql, *args):
    with _query(sql, args) as cursor:
        row = cursor.fetchone()
        return dict(row) if row is not None else None


def paged(sql, count_sql, args, page, page_size):
    page = max(1, page)
    size = min(200, max(1, page_size))
    total = next(iter(one(count_sql, *args).values()))
    offset = (page - 1) * size
    items = rows(sql + " LIMIT ? OFFSET ?", *args, size, offset) if offset < total else []
    return {"items": items, "total": total, "page": page, "pageSize": size}


def audit(actor, action, target):
    execute("INSERT INTO qd_audit(id,actor_id,action_code,target_id,created_at) VALUES(?,?,?,?,?)",
            uid(), actor, action, target, now())


def _local_script(script):
    # Keep the caller's transaction. sqlite3.executescript would commit before executing.
    statement = ""
    for line in script.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            execute(statement)
            statement = ""


def _check_indexes(version, tables, required_unique, required_indexes):
    marks = ",".join("?" for _ in tables)
    if is_mysql():
        indexes = rows(f"""
            SELECT table_name AS tbl, index_name AS idx, column_name AS col, non_unique=0 AS uq,
                   index_name='PRIMARY' AS pk
            FROM information_schema.statistics
            WHERE table_schema=DATABASE() AND table_name IN ({marks})
            ORDER BY table_name, index_name, seq_in_index
        """, *tables)
    else:
        indexes = rows(f"""
            SELECT t.name AS tbl, i.name AS idx, c.name AS col, i."unique" AS uq, i.origin='pk' AS pk
            FROM sqlite_master t JOIN pragma_index_list(t.name) i JOIN pragma_index_info(i.name) c
            WHERE t.type='table' AND t.name IN ({marks})
            ORDER BY t.name, i.name, c.seqno
        """, *tables)
    named, unique, primary = {}, {}, {}
    for entry in indexes:
        target = primary if entry["pk"] else unique if entry["uq"] else named
        target.setdefault((entry["tbl"], entry["idx"]), []).append(entry["col"] or "")
    # SQLite stores the report's INTEGER PRIMARY KEY directly in the rowid.
    expected = {table: ["id"] for table in tables}
    if "qd_role" in tables:
        expected["qd_role"] = ["code"]
    if version == "24":
        expected["qd_api_case_version"] = ["case_id", "version_no"]
        if is_mysql():
            expected["qd_api_report"] = ["run_order"]
        else:
            del expected["qd_api_report"]
    if {table: names for (table, _), names in primary.items()} != expected:
        raise RuntimeError(f"数据库 V{version} 主键不完整，请核对 database/README.md")
    keys = {(table, " ".join(names)) for (table, _), names in unique.items()}
    if not required_unique <= keys or any(named.get(idx) != names.split() for idx, names in required_indexes.items()):
        raise RuntimeError(f"数据库 V{version} 索引不完整，请核对 database/README.md")


def _check_references(version, tables, references):
    marks = ",".join("?" for _ in tables)
    if is_mysql():
        links = rows(f"""
            SELECT k.table_name AS tbl, k.column_name AS col, k.referenced_table_name AS parent_tbl,
                   k.referenced_column_name AS parent_col, r.delete_rule AS on_delete, r.update_rule AS on_update
            FROM information_schema.key_column_usage k JOIN information_schema.referential_constraints r
              ON r.constraint_schema=k.constraint_schema AND r.table_name=k.table_name
             AND r.constraint_name=k.constraint_name
            WHERE k.table_schema=DATABASE() AND k.table_name IN ({marks})
        """, *tables)
    else:
        links = rows(f"""
            SELECT t.name AS tbl, f."from" AS col, f."table" AS parent_tbl, f."to" AS parent_col, f.on_delete, f.on_update
            FROM sqlite_master t JOIN pragma_foreign_key_list(t.name) f
            WHERE t.type='table' AND t.name IN ({marks})
        """, *tables)
    required = {(table, col) for table, cols in tables.items() for col in cols.split() if col in references}
    for item in links:
        key = (item["tbl"], item["col"])
        allowed = {"SET NULL"} if key in V24_NULLABLE else {"RESTRICT", "NO ACTION"}
        if (key in required and item["parent_tbl"] == references[key[1]]
                and item["parent_col"] == "id" and item["on_delete"] in allowed
                and item["on_update"] in {"RESTRICT", "NO ACTION"}):
            required.remove(key)
        else:
            raise RuntimeError(f"数据库 V{version} 外键定义不匹配，请核对 database/README.md")
    if required:
        raise RuntimeError(f"数据库 V{version} 缺少外键，请核对 database/README.md")


def _check_schema(version):
    if is_mysql():
        columns = rows("""
            SELECT column_type AS field_type, column_default AS default_value,
                   table_name AS tbl, column_name AS col, data_type='json' AS is_json, is_nullable='YES' AS nullable,
                   (column_type='int unsigned' AND extra='auto_increment') AS auto_id,
                   (data_type='datetime' AND datetime_precision=0) AS clock
            FROM information_schema.columns WHERE table_schema=DATABASE() AND LEFT(table_name,3)='qd_'
            ORDER BY table_name, ordinal_position
        """)
    else:
        columns = rows("""
            SELECT c.type AS field_type, c.dflt_value AS default_value,
                   t.name AS tbl, c.name AS col, UPPER(c.type)='JSON' AS is_json, UPPER(c.type)='DATETIME' AS clock,
                   c."notnull"=0 AS nullable, (c.pk=1 AND UPPER(c.type)='INTEGER') AS auto_id
            FROM sqlite_master t JOIN pragma_table_info(t.name) c
            WHERE t.type='table' AND substr(t.name,1,3)='qd_'
            ORDER BY t.name, c.cid
        """)
    fields = {}
    for column in columns:
        fields.setdefault(column["tbl"], []).append(column["col"])
    clocks = sum(bool(column["clock"]) for column in columns)
    if version in ("24", "25", "26", "27"):
        for table, names in V24_COLUMNS.items():
            if fields.get(table) != names.split():
                raise RuntimeError(f"数据库 V24 缺少表或字段不匹配：{table}，请核对 database/README.md")
        for c in columns:
            if c["tbl"] not in V24_COLUMNS:
                continue
            name = c["col"]
            if (bool(c["is_json"]) != name.endswith("_json") or bool(c["clock"]) != name.endswith("_at")
                    or bool(c["nullable"]) != ((c["tbl"], name) in V24_NULLABLE)
                    or bool(c["auto_id"]) != (name == "run_order")):
                raise RuntimeError(f"数据库 V24 字段定义不匹配：{c['tbl']}.{name}，请核对 database/README.md")
        _check_indexes("24", V24_COLUMNS, V24_UNIQUE_KEYS, V24_INDEXES)
        _check_references("24", V24_COLUMNS, V24_REFERENCES)
    elif fields.keys() & V24_COLUMNS.keys():
        raise RuntimeError("数据库 V23 已存在部分 V24 结构，请核对 database/README.md")
    if version in ("26", "27"):
        for table, names in v26.PORTAL_COLUMNS.items():
            if fields.get(table) != names.split():
                raise RuntimeError(f"数据库 V26 字段不匹配：{table}，请核对 database/README.md")
        _check_indexes("26", v26.PORTAL_COLUMNS, v26.PORTAL_UNIQUE_KEYS, v26.PORTAL_INDEXES)
        _check_references("26", {"qd_project": v26.PORTAL_COLUMNS["qd_project"]},
                          {"source_id": "qd_source", "department_id": "qd_department"})
        _check_references("26", {"qd_workitem": v26.PORTAL_COLUMNS["qd_workitem"]},
                          {"project_id": "qd_project", "department_id": "qd_department"})
    if version in ("25", "26", "27"):
        if version == "27" and fields.keys() & v27.RETIRED:
            raise RuntimeError("数据库 V27 仍有旧评测项目表，请核对 database/README.md")
        tables, validate, unique, indexes, references = {
            "25": (V25_COLUMNS, v25.valid_column, v25.V25_UNIQUE_KEYS, v25.V25_INDEXES, v25.V25_REFERENCES),
            "26": (v26.V26_COLUMNS, v26.valid_column, v26.V26_UNIQUE_KEYS, v26.V26_INDEXES, v25.V25_REFERENCES),
            "27": (v27.V27_COLUMNS, v27.valid_column, v27.V27_UNIQUE_KEYS, v27.V27_INDEXES, v27.V27_REFERENCES),
        }[version]
        for table, names in tables.items():
            if fields.get(table) != names.split():
                raise RuntimeError(f"数据库 V{version} 缺少表或字段不匹配：{table}，请核对 database/README.md")
        for c in columns:
            if c["tbl"] in tables or (version in ("26", "27") and c["tbl"] in v26.PORTAL_COLUMNS):
                if not validate(c):
                    raise RuntimeError(f"数据库 V{version} 字段定义不匹配：{c['tbl']}.{c['col']}，请核对 database/README.md")
        _check_indexes(version, tables, unique, indexes)
        _check_references(version, tables, references)
        required_codes = {(t, code) for t, codes in v25.DICTIONARY_CODES.items() for code in codes}
        present = {(r["type"], r["code"]) for r in rows("SELECT type, code FROM qd_dict_item")}
        if not required_codes <= present:
            raise RuntimeError(f"数据库 V{version} 缺少必要字典项，请核对 database/README.md")
    elif fields.keys() & V25_COLUMNS.keys():
        raise RuntimeError(f"数据库 V{version} 已存在部分 V25 结构，请核对 database/README.md")
    # V23 includes both the former Java business tables and the Python session/department tables.
    baseline = fields.keys() - V24_COLUMNS.keys() - V25_COLUMNS.keys()
    required = {"qd_project_scope", "qd_feishu_requirement_export", "qd_role", "qd_user_department", "qd_session"}
    if (len(baseline) != 32 or sum(len(fields[t]) for t in baseline) != (268 if version in ("26", "27") else 261)
            or not required <= baseline
            or "parent_id" not in fields.get("qd_department", ())
            or clocks != {"23": 39, "24": 48, "25": 75, "26": 76, "27": 73}[version]):
        raise RuntimeError(f"数据库结构或时间列与 V{version} 不一致，请核对 database/README.md")


def initialize():
    """Reject an unreviewed or incomplete MySQL upgrade before any application writes."""
    if not is_mysql():
        connection().execute("PRAGMA journal_mode=WAL")
        schema = (SQL_DIR / "schema.sql").read_text(encoding="utf-8")
        schema = schema.replace("CURRENT_TIMESTAMP", "datetime('now', '+8 hours')")
        with transaction():
            if not one("SELECT name FROM sqlite_master WHERE type='table' AND name='qd_user'"):
                _local_script(schema)
            elif "parent_id" not in {row["name"] for row in rows("PRAGMA table_info(qd_department)")}:
                _local_script((SQL_DIR / "legacy/upgrade_department_tree.sql").read_text(encoding="utf-8"))
        if not one("SELECT 1 FROM qd_setting WHERE setting_key='schema-version'"):
            from .local_upgrade import upgrade
            upgrade(connection(), schema)
    try:
        row = one("SELECT setting_value FROM qd_setting WHERE setting_key='schema-version'")
        if not row or row["setting_value"] not in ("23", "24", "25", "26", SCHEMA_VERSION):
            raise RuntimeError(f"需要完整的数据库 V23、V24、V25、V26 或 V{SCHEMA_VERSION}，请按 database/README.md 核对并升级")
        version = row["setting_value"]
        _check_schema(version)
        current_app.config["SCHEMA_VERSION"] = version
    except (pymysql.err.ProgrammingError, pymysql.err.OperationalError) as exc:
        if exc.args[0] in (1146, 1054):
            raise RuntimeError("MySQL 缺少必需表或字段，请先按 database/README.md 审核并执行对应 SQL") from exc
        raise
