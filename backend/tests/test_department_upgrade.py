"""Exercise SQLite preview upgrades without accessing any configured environment."""
from datetime import datetime
from pathlib import Path
import sqlite3

import pytest
from flask import Flask, current_app

from qa_diamond import db


SQL = Path(__file__).resolve().parents[2] / "database"


@pytest.fixture
def preview(tmp_path):
    app = Flask(__name__)
    app.config.update(DB_MODE="local", RUNTIME_DIR=tmp_path)
    app.teardown_appcontext(db.close_connection)
    with app.app_context():
        connection = db.connection()
        # Recreate the old preview from archived SQL. V16's MySQL primary-key
        # replacement needs SQLite syntax and the old session table was Python-only.
        sources = (SQL / "legacy/common").glob("V*.sql")
        for path in sorted(sources, key=lambda p: int(p.name[1:].split("_")[0])):
            sql = path.read_text(encoding="utf-8")
            if path.name.startswith("V15__"):
                sql = sql.replace("PRIMARY KEY (user_id, project_scope)",
                                  "view_key VARCHAR(8) NOT NULL DEFAULT 'all', PRIMARY KEY (user_id, project_scope, view_key)")
                v16 = (SQL / "legacy/mysql/V16__requirement_follow_views.sql").read_text(encoding="utf-8")
                sql += v16[v16.index("CREATE TABLE"):]
            connection.executescript(sql)
        connection.executescript((SQL / "legacy/flat_departments_draft.sql").read_text(encoding="utf-8"))
        connection.executescript("""
            CREATE TABLE qd_session(token_hash CHAR(64) PRIMARY KEY, data_json TEXT NOT NULL, expires_at BIGINT NOT NULL);
            CREATE INDEX idx_session_expiration ON qd_session(expires_at);
            INSERT INTO qd_user(id,username,display_name,password_hash,role_code,created_at,updated_at)
            VALUES('user','member','成员','fixture','QA',1796951287123,1796951287999);
            INSERT INTO qd_requirement_list_preference(user_id,project_scope,visible_keys_json) VALUES('user','','[]');
        """)
        yield connection


@pytest.mark.parametrize("existing", [[], [("old", "原有部门")], [("old", "原有部门"), ("head", "总部")]])
def test_local_flat_department_upgrade(preview, existing):
    for key, name in existing:
        preview.execute("INSERT INTO qd_department VALUES (?,?,?,1796951287123)", (key, name, name))
    if existing:
        preview.execute("INSERT INTO qd_user_department VALUES ('user','old')")
    db.initialize()
    db.initialize()
    assert current_app.config["SCHEMA_VERSION"] == "23"
    assert db.one("SELECT 1 FROM sqlite_master WHERE name='qd_business_line'") is None
    parents = dict(preview.execute("SELECT id,parent_id FROM qd_department"))
    if existing:
        root = "head" if len(existing) == 2 else "hq"
        assert parents == {root: None, "old": root}
        assert db.one("SELECT department_id FROM qd_user_department") == {"department_id": "old"}
        assert db.one("SELECT created_at FROM qd_department WHERE id='old'")["created_at"] == datetime(2026, 12, 11, 9, 8, 7)
    else:
        assert parents == {"hq": None, "platform": "hq", "engineering": "platform", "industry": "hq"}
    assert db.one("SELECT created_at FROM qd_role WHERE code='DEV'")["created_at"].year > 1970
    with pytest.raises(sqlite3.IntegrityError):
        preview.execute("UPDATE qd_department SET parent_id='missing'")


def test_local_preview_converts_milliseconds_preserving_order_and_references(preview):
    preview.executescript((SQL / "legacy/upgrade_department_tree.sql").read_text(encoding="utf-8"))
    preview.executescript("""
        INSERT INTO qd_user_department VALUES ('user','engineering');
        INSERT INTO qd_session VALUES ('token','{}',1796951287123);
        INSERT INTO qd_execution_lock VALUES ('sync','user',0);
        INSERT INTO qd_source(id,edition,base_url,organization_id,credential_cipher,created_at)
        VALUES ('src','CENTRAL','local','org','fixture',1796951287123);
        INSERT INTO qd_project(id,source_id,external_id,name,code,source_status,synced_at)
        VALUES ('p','src','id','项目','code','',1796951287123);
        INSERT INTO qd_feishu_requirement_export(id,actor_id,document_token,table_id,target_name,project_id,
                                                  connector_revision,status,added_fields_json,created_at)
        VALUES ('z','user','doc','tbl','表','',1,'SUCCESS','[]',1796951287123),
               ('a','user','doc','tbl','表','',1,'SUCCESS','[]',1796951287456);
        INSERT INTO qd_job(id,name,kind,sync_mode,selected_projects,cron_expression,updated_at)
        VALUES ('job','历史','REQUIREMENT','FULL','[]','',1796951287123);
        INSERT INTO qd_run(id,batch_id,job_id,trigger_type,status,config_snapshot,scope_snapshot,started_at,message)
        VALUES ('z','b','job','MANUAL','SUCCESS','{}','[]',1796951287123,''),
               ('a','b','job','MANUAL','SUCCESS','{"updatedAfter":0}','[]',1796951287456,'');
        INSERT INTO qd_run_project(id,run_id,project_name,status,window_start,strategy,message)
        VALUES ('z','z','项目','SUCCESS',0,'FULL',''),('a','a','项目','SUCCESS',0,'FULL','');
        INSERT INTO qd_run_log(id,run_id,logged_at,level_code,message)
        VALUES ('z','a',1796951287123,'INFO',''),('a','a',1796951287456,'INFO','');
    """)
    db.initialize()
    db.initialize()
    assert db.one("SELECT setting_value FROM qd_setting WHERE setting_key='schema-version'")["setting_value"] == "23"
    assert db.one("SELECT department_id FROM qd_user_department")["department_id"] == "engineering"
    assert db.one("SELECT user_id FROM qd_requirement_list_preference")["user_id"] == "user"
    assert preview.execute("PRAGMA foreign_key_check").fetchone() is None
    assert preview.execute("SELECT 1 FROM sqlite_master WHERE name='idx_session_expiration'").fetchone()
    local = datetime(2026, 12, 11, 9, 8, 7)
    assert db.one("SELECT created_at,updated_at FROM qd_user") == {"created_at": local, "updated_at": local}
    assert db.one("SELECT expires_at FROM qd_session")["expires_at"] == local
    assert db.one("SELECT expires_at FROM qd_execution_lock")["expires_at"] is None
    assert db.one("SELECT source_modified FROM qd_project")["source_modified"] is None
    assert dict(preview.execute("SELECT id,window_start FROM qd_run_project")) == {"z": None, "a": datetime(1970, 1, 1, 8)}
    for table, order in (("qd_run", "start_order"), ("qd_run_log", "log_order"),
                         ("qd_feishu_requirement_export", "submit_order")):
        assert dict(preview.execute(f"SELECT id,{order} FROM {table}")) == {"z": 0, "a": 1}


def test_invalid_preview_time_rolls_back_all_rebuilds(preview):
    preview.executescript((SQL / "legacy/upgrade_department_tree.sql").read_text(encoding="utf-8"))
    preview.execute("INSERT INTO qd_session VALUES ('token','{}','invalid')")
    with pytest.raises(sqlite3.OperationalError):
        db.initialize()
    assert not preview.in_transaction
    assert preview.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert db.one("SELECT created_at FROM qd_user")["created_at"] == 1796951287123
    assert db.one("SELECT user_id FROM qd_requirement_list_preference")["user_id"] == "user"
    assert db.one("SELECT 1 FROM qd_setting WHERE setting_key='schema-version'") is None
    assert db.one("SELECT 1 FROM sqlite_master WHERE name='_qd_next'") is None
