"""Check V24 DDL and startup guards in isolated test directories only."""
import json
import sqlite3

from flask import Flask
import pytest

import qa_diamond
from qa_diamond import db
from qa_diamond.local_upgrade import portal_schema_v23


@pytest.fixture
def local_app(tmp_path):
    app = Flask(__name__)
    app.config.update(TESTING=True, DB_MODE="local", RUNTIME_DIR=tmp_path)
    app.teardown_appcontext(db.close_connection)
    with app.app_context():
        yield app


@pytest.fixture
def database(local_app):
    db.initialize()
    assert local_app.config["SCHEMA_VERSION"] == "27"
    return db.connection()


def test_full_and_incremental_automation_ddl_match(local_app):
    schema = (db.SQL_DIR / "schema.sql").read_text(encoding="utf-8")
    migration = (db.SQL_DIR / "legacy/mysql/V24__api_automation.sql").read_text(encoding="utf-8")
    ddl = migration[migration.index("CREATE TABLE qd_business_line"):migration.rindex("UPDATE qd_setting")]
    start = schema.index("CREATE TABLE qd_business_line")
    assert ddl == schema[start:schema.index("CREATE TABLE qd_dict_item", start)]

    # Exercise the shared DDL starting with V23. The MySQL-specific preflight runs in check_mysql.py.
    conn = db.connection()
    conn.executescript(portal_schema_v23(schema))
    conn.executescript("""
        INSERT INTO qd_setting VALUES ('schema-version','23');
        INSERT INTO qd_user(id,username,display_name,password_hash,role_code,created_at,updated_at)
        VALUES('u','user','测试','fixture','QA',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP);
        INSERT INTO qd_user_department VALUES ('u','platform');
    """)
    db.initialize()
    assert local_app.config["SCHEMA_VERSION"] == "23"
    conn.executescript(migration[migration.index("UPDATE qd_setting"):])
    db.initialize()
    assert local_app.config["SCHEMA_VERSION"] == "24"
    assert db.one("SELECT * FROM qd_user_department") == {"user_id": "u", "department_id": "platform"}
    assert len(db.V24_COLUMNS) == 7
    assert sum(len(names.split()) for names in db.V24_COLUMNS.values()) == 64
    assert db.one("""SELECT COUNT(DISTINCT t.name) AS tables_, COUNT(*) AS columns_,
                            SUM(c.type='JSON') AS json_, SUM(c.type='DATETIME') AS datetimes_
                     FROM sqlite_master t JOIN pragma_table_info(t.name) c
                     WHERE t.type='table' AND substr(t.name,1,3)='qd_'""") == {
        "tables_": 39, "columns_": 325, "json_": 6, "datetimes_": 48,
    }
    for table in db.V24_COLUMNS:
        assert f"'{table}'" in migration[:migration.index("FROM information_schema.columns")]
        assert not db.rows(f"SELECT * FROM {table}")
        assert all(c["dflt_value"] is None for c in db.rows(f"PRAGMA table_info({table})"))
    assert not db.rows("PRAGMA foreign_key_check")


@pytest.mark.parametrize("change", [
    "UPDATE qd_setting SET setting_value='23-to-24' WHERE setting_key='schema-version'",
    "UPDATE qd_setting SET setting_value='23' WHERE setting_key='schema-version'",
    "DROP TABLE qd_api_report",
    "DROP INDEX idx_api_report_department_time",
    "DROP INDEX idx_api_report_latest",
    "DROP INDEX idx_api_case_line_time",
    "DROP INDEX idx_api_version_service",
    "DROP TABLE qd_api_case_version",
    "ALTER TABLE qd_api_scene ADD COLUMN environment_id VARCHAR(36)",
    "ALTER TABLE qd_api_scene ADD COLUMN case_count INT",
    "ALTER TABLE qd_api_environment RENAME COLUMN variables_json TO missing",
    "ALTER TABLE qd_api_report RENAME COLUMN request_id TO batch_id",
    "ALTER TABLE qd_api_case RENAME COLUMN active_version_no TO missing",
    "ALTER TABLE qd_api_environment RENAME COLUMN service_configs_json TO missing",
    "DROP TABLE qd_user_department",
])
def test_reject_mixed_or_partial_schema(database, change):
    database.execute(change)
    with pytest.raises(RuntimeError, match="database/README.md"):
        db.initialize()


@pytest.mark.parametrize("original, replacement", [
    ("case_ids_json JSON", "case_ids_json LONGTEXT"),
    ("service_configs_json JSON", "service_configs_json LONGTEXT"),
    ("review_log_json JSON", "review_log_json LONGTEXT"),
    ("template_json JSON", "template_json TEXT"),
    ("active_version_no INT", "active_version_no INT NOT NULL"),
    ("passed_count INT", "passed_count INT NOT NULL"),
    ("run_order INTEGER", "run_order INT"),
    ("PRIMARY KEY (case_id, version_no)", "PRIMARY KEY (version_no, case_id)"),
    ("UNIQUE (actor_id, request_id)", "UNIQUE (request_id)"),
    ("qd_api_report(environment_id, started_at, run_order)", "qd_api_report(environment_id, started_at)"),
    ("REFERENCES qd_api_scene(id) ON DELETE SET NULL", "REFERENCES qd_api_scene(id) ON DELETE CASCADE"),
    ("FOREIGN KEY (service_id) REFERENCES qd_business_service(id),", ""),
])
def test_reject_wrong_types_or_indexes(local_app, original, replacement):
    schema = (db.SQL_DIR / "schema.sql").read_text(encoding="utf-8")
    assert original in schema
    db.connection().executescript(schema.replace(original, replacement))
    with pytest.raises(RuntimeError, match="database/README.md"):
        db.initialize()


def test_reject_previous_v24_draft_even_with_version_marker(local_app):
    schema = (db.SQL_DIR / "schema.sql").read_text(encoding="utf-8")
    old_draft = schema[:schema.index("CREATE TABLE qd_business_service")] + schema[schema.index("CREATE TABLE qd_api_scene"):]
    old_draft = old_draft.replace("case_ids_json JSON", "service VARCHAR(80) NOT NULL, cases_json JSON")
    db.connection().executescript(old_draft)
    with pytest.raises(RuntimeError, match="V24"):
        db.initialize()


def test_department_and_business_line_boundaries(database):
    database.executescript("""
        INSERT INTO qd_user(id,username,display_name,password_hash,role_code,created_at,updated_at)
        VALUES('u','user','测试','fixture','QA',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP);
        INSERT INTO qd_business_line VALUES ('line','hq','交易','交易',1),
            ('other','industry','交易','交易',1), ('second','hq','仓储','仓储',1);
    """)
    for department in ("hq", "missing"):
        with pytest.raises(sqlite3.IntegrityError):
            database.execute("INSERT INTO qd_business_line VALUES ('copy',?,'交易','交易',1)", (department,))
    service = "INSERT INTO qd_business_service VALUES (?, ?, '订单', '订单', 1)"
    case = """INSERT INTO qd_api_case VALUES
              (?, ?, '查单', '查单', NULL, 1, 'u', CURRENT_TIMESTAMP)"""
    scene = """INSERT INTO qd_api_scene VALUES
               (?, ?, '查询', '查询', '["case1"]', 1, 'u', CURRENT_TIMESTAMP)"""
    environment = """INSERT INTO qd_api_environment VALUES
                     (?, ?, '测试', '测试', 'https://example.invalid', 5000, '{}', 1, 'u', CURRENT_TIMESTAMP, '{}')"""
    # Scenes exist before any environments. Names are unique only within each business line.
    for statement in (service, case, scene, environment):
        for line in ("line", "second", "other"):
            database.execute(statement, (line, line))
        for line in ("line", "missing"):
            with pytest.raises(sqlite3.IntegrityError):
                database.execute(statement, ("copy", line))
    with pytest.raises(sqlite3.IntegrityError):
        database.execute("DELETE FROM qd_business_line WHERE id='line'")
    database.execute("DELETE FROM qd_api_environment WHERE id='line'")
    assert db.one("SELECT business_line_id FROM qd_api_scene WHERE id='line'") == {"business_line_id": "line"}


def test_version_identity_publication_and_references(database):
    database.executescript("""
        INSERT INTO qd_user(id,username,display_name,password_hash,role_code,created_at,updated_at)
        VALUES('u','user','测试','fixture','QA',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP);
        INSERT INTO qd_business_line VALUES ('l','hq','交易','交易',1);
        INSERT INTO qd_business_service VALUES ('s','l','订单','订单',1);
        INSERT INTO qd_api_case VALUES ('c','l','查单','查单',NULL,1,'u',CURRENT_TIMESTAMP);
    """)
    version = """INSERT INTO qd_api_case_version VALUES
                 ('c', ?, ?, '{}', ?, 'u', '[]', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, ?)"""
    database.execute(version, (1, "s", "PUBLISHED", "2026-12-17 18:00:00"))
    database.execute(version, (2, "s", "DRAFT", None))
    for args in ((1, "s", "DRAFT", None), (3, "missing", "DRAFT", None),
                 (3, "s", "PUBLISHED", None), (3, "s", "REJECTED", "2026-12-17 18:00:00")):
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(version, args)
    with pytest.raises(sqlite3.IntegrityError):
        database.execute("DELETE FROM qd_business_service WHERE id='s'")
    assert not db.rows("PRAGMA foreign_key_check")


def test_only_complete_reports_can_have_results(database):
    database.executescript("""
        INSERT INTO qd_user(id,username,display_name,password_hash,role_code,created_at,updated_at)
        VALUES('u','user','测试','fixture','QA',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP);
        INSERT INTO qd_business_line VALUES ('l','hq','交易','交易',1);
        INSERT INTO qd_api_report(id,request_id,department_id,business_line_id,scene_revision,
                                  environment_revision,actor_id,state,case_count,snapshot_json,started_at,expires_at)
        VALUES('r', 'request', 'hq', 'l', 1, 1, 'u', 'RUNNING', 3, '{}', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP);
    """)
    update = """UPDATE qd_api_report SET state=?, case_count=?, passed_count=?, finished_at=? WHERE id='r'"""
    stamp = "2026-12-17 18:00:00"
    for args in (("RUNNING", 3, 0, None), ("RUNNING", 31, None, None), ("STOPPED", 3, 2, stamp),
                 ("COMPLETED", 3, None, stamp), ("COMPLETED", 3, 4, stamp), ("COMPLETED", 3, -1, stamp),
                 ("COMPLETED", 0, 0, stamp), ("COMPLETED", 3, 2, None), ("INTERRUPTED", 3, None, None)):
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(update, args)
    for args in (("STOPPED", 3, None, stamp), ("COMPLETED", 3, 0, stamp),
                 ("COMPLETED", 3, 2, stamp), ("COMPLETED", 3, 3, stamp)):
        database.execute(update, args)


def test_database_orders_same_second_reports_across_scenes_and_preserves_snapshots(tmp_path):
    # The opt-in MySQL check also runs this test against its disposable database.
    app = qa_diamond.create_app({"TESTING": True, "RUNTIME_DIR": tmp_path})
    with app.app_context(), db.transaction():
        user = db.one("SELECT id FROM qd_user WHERE username='admin'")["id"]
        stamp = db.now()
        db.execute("INSERT INTO qd_business_line VALUES ('line','hq','交易','交易',1)")
        db.execute("INSERT INTO qd_business_service VALUES ('svc','line','订单','订单',1)")
        for scene in ("first", "second"):
            db.execute("""INSERT INTO qd_api_scene VALUES
                          (?, 'line', ?, ?, '["case1","case2"]', 1, ?, ?)""", scene, scene, scene, user, stamp)
        for env in ("dev", "uat"):
            db.execute("""INSERT INTO qd_api_environment VALUES
                          (?, 'line', ?, ?, 'https://example.invalid', 5000, ?, 1, ?, ?, ?)""",
                       env, env, env, json.dumps({"tenant": env}), user, stamp,
                       json.dumps({"svc": {"variables": {"tenant": "orders-" + env}}}))
        assert db.one("SELECT JSON_LENGTH(case_ids_json) AS n FROM qd_api_scene WHERE id='first'")["n"] == 2
        assert json.loads(db.one("SELECT variables_json FROM qd_api_environment WHERE id='uat'")["variables_json"]) == {
            "tenant": "uat",
        }

        profiles = db.one("SELECT service_configs_json FROM qd_api_environment WHERE id='uat'")
        assert json.loads(profiles["service_configs_json"])["svc"]["variables"] == {"tenant": "orders-uat"}

        def report(identifier, request_id, scene, environment):
            db.execute("""INSERT INTO qd_api_report(id,request_id,department_id,business_line_id,scene_id,environment_id,
                              scene_revision,environment_revision,actor_id,state,case_count,passed_count,
                              snapshot_json,started_at,finished_at,expires_at)
                          VALUES (?, ?, 'hq', 'line', ?, ?, 1, 1, ?, 'COMPLETED', 2, 1, ?, ?, ?, ?)""",
                       identifier, request_id, scene, environment, user,
                       json.dumps({"environmentId": environment}), stamp, stamp, stamp)

        report("z", "one", "first", "dev")
        report("y", "four", "first", "uat")
        report("b", "two", "first", "dev")
        report("a", "three", "second", "dev")
        ordered = db.rows("SELECT id FROM qd_api_report ORDER BY started_at DESC,run_order DESC")
        assert [item["id"] for item in ordered] == ["a", "b", "y", "z"]
        with pytest.raises(db.IntegrityError):
            report("copy", "one", "first", "uat")
        with pytest.raises(db.IntegrityError):
            report("z", "five", "second", "dev")
        db.execute("DELETE FROM qd_api_environment WHERE business_line_id='line'")
        db.execute("DELETE FROM qd_api_scene WHERE id='first'")
        reports = db.rows("""SELECT department_id,business_line_id,scene_id,environment_id,snapshot_json
                             FROM qd_api_report WHERE id IN ('z','y') ORDER BY run_order""")
        assert [json.loads(row.pop("snapshot_json"))["environmentId"] for row in reports] == ["dev", "uat"]
        assert reports == [{"department_id": "hq", "business_line_id": "line", "scene_id": None,
                            "environment_id": None}] * 2
