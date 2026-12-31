"""Check V25 compatibility and current evaluation DDL in isolated SQLite files."""
import sqlite3

from flask import Flask
import pytest

from qa_diamond import db, schema_v25
from qa_diamond.local_upgrade import portal_schema_v23
from test_department_schema import v26_schema


@pytest.fixture
def local_app(tmp_path):
    app = Flask(__name__)
    app.config.update(TESTING=True, DB_MODE="local", RUNTIME_DIR=tmp_path)
    app.teardown_appcontext(db.close_connection)
    with app.app_context():
        yield app


def test_v24_increment_to_v25(local_app):
    schema = (db.SQL_DIR / "schema.sql").read_text(encoding="utf-8")
    migration = (db.SQL_DIR / "legacy/mysql/V25__agent_evaluation.sql").read_text(encoding="utf-8")
    v24 = (db.SQL_DIR / "legacy/mysql/V24__api_automation.sql").read_text(encoding="utf-8")
    for table in schema_v25.V25_COLUMNS:
        assert f"'{table}'" in migration[:migration.index("FROM information_schema.columns")]

    # Only check_mysql.py verifies the MySQL-specific preflight.
    conn = db.connection()
    conn.executescript(portal_schema_v23(schema))
    conn.executescript(v24[v24.index("CREATE TABLE qd_business_line"):v24.rindex("UPDATE qd_setting")])
    conn.executescript("""
        INSERT INTO qd_setting VALUES ('schema-version','24');
        INSERT INTO qd_business_line VALUES ('line','platform','业务线','line',1);
    """)
    db.initialize()
    assert local_app.config["SCHEMA_VERSION"] == "24"
    conn.executescript(migration[migration.index("UPDATE qd_setting"):])
    db.initialize()
    assert local_app.config["SCHEMA_VERSION"] == "25"
    assert db.one("SELECT name FROM qd_business_line WHERE id='line'") == {"name": "业务线"}
    assert db.one("""SELECT COUNT(DISTINCT t.name) AS tables_, COUNT(*) AS columns_,
                            SUM(c.type='JSON') AS json_, SUM(c.type='DATETIME') AS datetimes_
                     FROM sqlite_master t JOIN pragma_table_info(t.name) c
                     WHERE t.type='table' AND substr(t.name,1,3)='qd_'""") == {
        "tables_": 51, "columns_": 470, "json_": 14, "datetimes_": 75,
    }
    assert len(schema_v25.V25_COLUMNS) == 12
    for table in schema_v25.V25_COLUMNS.keys() - {"qd_dict_item"}:
        assert not db.rows(f"SELECT * FROM {table}")
    assert not db.rows("PRAGMA foreign_key_check")


def test_dictionary_defaults_and_constraints(local_app):
    db.initialize()
    for kind, labels in {
        "执行方式": ["在线执行", "历史回放", "离线评测"],
        "测试身份": ["销售", "二级公司主管", "一级公司主管", "总部权限"],
        "评测维度": ["结果交付", "意图与决策", "记忆与检索", "工具实调", "流程编排", "安全与权限", "性能与成本", "评测治理"],
    }.items():
        items = db.rows("SELECT * FROM qd_dict_item WHERE type=? ORDER BY sort_order", kind)
        assert [r["label"] for r in items] == labels
        assert {r["code"] for r in items} == schema_v25.DICTIONARY_CODES[kind]
        for i, item in enumerate(items, 1):
            assert item["sort_order"] == i * 10
            assert item["updated_by"] is None and item["revision"] == item["enabled"] == 1
    for update in ("sort_order=-1", "sort_order=1000", "code='D2'", "label='意图与决策'", "updated_by='absent'"):
        with pytest.raises(sqlite3.IntegrityError):
            db.connection().execute(f"UPDATE qd_dict_item SET {update} WHERE code='D1'")
    db.execute("UPDATE qd_dict_item SET label='回答交付',revision=2 WHERE code='D1'")
    db.execute("UPDATE qd_dict_item SET enabled=0 WHERE type='执行方式'")
    db.initialize()
    assert db.one("SELECT label FROM qd_dict_item WHERE code='D1'")["label"] == "回答交付"
    assert not db.rows("SELECT * FROM qd_dict_item WHERE type='执行方式' AND enabled=1")


@pytest.mark.parametrize("change", [
    "UPDATE qd_setting SET setting_value='24-to-25' WHERE setting_key='schema-version'",
    "UPDATE qd_setting SET setting_value='24' WHERE setting_key='schema-version'",
    "DROP TABLE qd_eval_action",
    "DROP INDEX idx_eval_trial_state",
    "DELETE FROM qd_dict_item WHERE code='D8'",
    "ALTER TABLE qd_eval_revision RENAME COLUMN version_no TO build_version",
])
def test_reject_partial_evaluation_schema(local_app, change):
    db.initialize()
    db.connection().execute(change)
    with pytest.raises(RuntimeError, match="database/README.md"):
        db.initialize()


@pytest.mark.parametrize(("old", "new"), [
    ("manifest_json JSON NOT NULL", "manifest_json TEXT NOT NULL"),
    ("score DECIMAL(7,4)", "score DECIMAL(7,3)"),
    ("asset_key VARCHAR(160)", "asset_key VARCHAR(36)"),
    ("valid_until DATETIME", "valid_until DATETIME NOT NULL"),
    ("sort_order INT NOT NULL DEFAULT 0", "sort_order INT NOT NULL DEFAULT 1"),
    ("UNIQUE (project_id, agent_key)", "UNIQUE (agent_key)"),
    ("FOREIGN KEY (scheme_revision_id) REFERENCES qd_eval_revision(id)",
     "FOREIGN KEY (scheme_revision_id) REFERENCES qd_eval_revision(id) ON DELETE CASCADE"),
])
@pytest.mark.parametrize("version", ["25", "26", "27"])
def test_reject_evaluation_contract_drift(local_app, old, new, version):
    schema = (db.SQL_DIR / "schema.sql").read_text(encoding="utf-8")
    if version == "26":
        schema = v26_schema()
    if version == "27":
        old = old.replace("project_id, agent_key", "department_id, agent_key")
    if version == "25":
        v24 = (db.SQL_DIR / "legacy/mysql/V24__api_automation.sql").read_text(encoding="utf-8")
        v25 = (db.SQL_DIR / "legacy/mysql/V25__agent_evaluation.sql").read_text(encoding="utf-8")
        schema = (portal_schema_v23(schema)
                  + v24[v24.index("CREATE TABLE qd_business_line"):v24.rindex("UPDATE qd_setting")]
                  + v25[v25.index("CREATE TABLE qd_dict_item"):v25.rindex("UPDATE qd_setting")]
                  + "INSERT INTO qd_setting VALUES ('schema-version','25');")
    assert old in schema
    db.connection().executescript(schema.replace(old, new))
    with pytest.raises(RuntimeError, match=f"V{version}"):
        db.initialize()
