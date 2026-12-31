"""One-time SQLite preview upgrade from millisecond columns to V23 local time."""

from contextlib import closing
from datetime import datetime, timedelta
import sqlite3


# Keep the original millisecond ordering for records in the same second.
_ORDERS = {
    "qd_run": ("start_order", "job_id", "started_at"),
    "qd_run_log": ("log_order", "run_id", "logged_at"),
    "qd_feishu_requirement_export": ("submit_order", "actor_id", "created_at"),
}


def _local_time(value):
    if value is None:
        return None
    # Invalid values must fail the transaction, even for nullable columns.
    return (datetime(1970, 1, 1, 8) + timedelta(seconds=value // 1000)).isoformat(" ")


def _time_expression(table, column):
    if column == "source_modified" or (table, column) == ("qd_execution_lock", "expires_at"):
        return f"qd_local_time(NULLIF({column}, 0))"
    if table in ("qd_role", "qd_department"):
        # Early previews used small integers as sort positions for seeded records.
        return """CASE WHEN created_at BETWEEN 1 AND 4 THEN datetime('now', '+8 hours')
                       ELSE qd_local_time(created_at) END"""
    if (table, column) == ("qd_run_project", "window_start"):
        return """CASE WHEN window_start=0 AND strategy<>'REMOTE_MODIFIED_WINDOW' AND EXISTS (
                    SELECT 1 FROM qd_run WHERE id=qd_run_project.run_id
                      AND CASE WHEN json_valid(config_snapshot)
                               THEN json_extract(config_snapshot, '$.updatedAfter') IS NULL ELSE 0 END
                  ) THEN NULL ELSE qd_local_time(window_start) END"""
    return f"qd_local_time({column})"


def _rebuild(db, schema, table, definition):
    columns = {row[1]: row[2] for row in schema.execute(f"PRAGMA table_info({table})")}
    if "DATETIME" not in columns.values():
        return
    old = {row[1]: row[2] for row in db.execute(f"PRAGMA table_info({table})")}
    if old == columns:
        return
    order, scope, submitted = _ORDERS.get(table, (None, None, None))
    if old.keys() != columns.keys() - {order}:
        raise RuntimeError(f"本地预览库 {table} 结构与旧版不符，已取消升级")
    values = []
    for column, kind in columns.items():
        if column == order:
            values.append(f"ROW_NUMBER() OVER (PARTITION BY {scope}, {submitted}/1000 ORDER BY {submitted}, id) - 1")
        elif kind == "DATETIME":
            values.append(_time_expression(table, column))
        else:
            values.append(column)

    objects = {}
    for source in (db, schema):
        objects.update(source.execute("""SELECT name,sql FROM sqlite_master WHERE tbl_name=?
                                        AND type IN ('index','trigger') AND sql IS NOT NULL""", (table,)))
    db.execute(definition.replace(f"CREATE TABLE {table}", "CREATE TABLE _qd_next", 1))
    db.execute(f"INSERT INTO _qd_next SELECT {', '.join(values)} FROM {table}")
    db.execute(f"DROP TABLE {table}")
    db.execute(f"ALTER TABLE _qd_next RENAME TO {table}")
    for sql in objects.values():
        db.execute(sql)


def portal_schema_v23(schema_sql):
    """Use the V23 portal columns when rebuilding an archived millisecond preview.

    V24 and V25 only append tables. V26 adds department scope columns and constraints
    to three V23 tables. Never use those to reinterpret the old preview's access rules.
    """
    before = schema_sql.partition("CREATE TABLE qd_business_line")[0]
    added = {
        "qd_project": {"department_id", "revision", "updated_at"},
        "qd_workitem": {"department_id", "department_revision"},
        "qd_role": {"eval_permissions", "revision"},
    }
    for table, extra in added.items():
        head, marker, rest = before.partition(f"CREATE TABLE {table} (")
        body, end, tail = rest.partition("\n)")
        if not marker or not end:
            raise RuntimeError(f"缺少历史表结构 {table}，已取消升级")
        kept = []
        for line in body.strip("\n").splitlines():
            col = line.split()[0]
            if col in extra or col == "CONSTRAINT":
                continue
            if table == "qd_project" and col in {"source_id", "external_id", "synced_at"}:
                line = line.replace(" /*!", " NOT NULL /*!", 1)
            kept.append(line)
        before = head + marker + "\n" + "\n".join(kept).rstrip(",") + end + tail
    return "\n".join(line for line in before.splitlines()
                     if not line.startswith("CREATE INDEX idx_workitem_department "))


def upgrade(connection, schema_sql):
    """Read DDL from an empty database. Never replay the seed data on an existing one."""
    if connection.in_transaction:
        raise RuntimeError("本地预览库升级必须在独立事务内进行")
    with closing(sqlite3.connect(":memory:")) as schema:
        schema.executescript(portal_schema_v23(schema_sql))
        # Avoid firing ON DELETE CASCADE while replacing parent tables.
        foreign_keys = connection.execute("PRAGMA foreign_keys").fetchone()[0]
        connection.execute("PRAGMA foreign_keys=OFF")
        connection.create_function("qd_local_time", 1, _local_time)
        try:
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                if connection.execute("SELECT 1 FROM qd_setting WHERE setting_key='schema-version'").fetchone():
                    return
                for table, definition in schema.execute("SELECT name,sql FROM sqlite_master WHERE type='table'"):
                    _rebuild(connection, schema, table, definition)
                if connection.execute("PRAGMA foreign_key_check").fetchone():
                    raise RuntimeError("本地预览库存在无效关联，已取消升级")
                connection.execute("INSERT INTO qd_setting VALUES ('schema-version','23')")
        finally:
            connection.create_function("qd_local_time", 1, None)
            connection.execute(f"PRAGMA foreign_keys={foreign_keys}")
