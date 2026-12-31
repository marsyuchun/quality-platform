"""V26 portal backfill and V27 evaluation migration checks in isolated temporary databases."""
import re
import sqlite3

from flask import Flask
import pytest

from qa_diamond import db, schema_v26, schema_v27


SCHEMA = (db.SQL_DIR / "schema.sql").read_text(encoding="utf-8")
MIGRATION = (db.SQL_DIR / "migrations/V26__department_permissions.sql").read_text(encoding="utf-8")
V27 = (db.SQL_DIR / "migrations/V27__eval_department.sql").read_text(encoding="utf-8")
TARGETS = [
    ("0ff5bf35-2170-4474-a175-3f57d13e16a8", "GTMS", "商业化SCRM"),
    ("7bb6c0fa-a638-43f3-b7e1-ab94044f0b3f", "ELCU", "CRM项目"),
]


@pytest.fixture
def local_app(tmp_path):
    app = Flask(__name__)
    app.config.update(TESTING=True, DB_MODE="local", RUNTIME_DIR=tmp_path)
    app.teardown_appcontext(db.close_connection)
    with app.app_context():
        yield app


def test_v27_full_schema_and_migrations_agree(local_app):
    assert not {"project_id", "business_line_id", "source_project_id"} & schema_v27.V27_REFERENCES.keys()
    assert "qd_business_line" not in schema_v27.V27_REFERENCES.values()
    db.initialize()
    assert local_app.config["SCHEMA_VERSION"] == "27"
    assert db.one("""SELECT COUNT(DISTINCT t.name) AS tables_, COUNT(*) AS columns_,
                            SUM(c.type='JSON') AS json_, SUM(c.type='DATETIME') AS datetimes_
                     FROM sqlite_master t JOIN pragma_table_info(t.name) c
                     WHERE t.type='table' AND substr(t.name,1,3)='qd_'""") == {
        "tables_": 49, "columns_": 458, "json_": 13, "datetimes_": 73,
    }
    assert not db.rows("PRAGMA foreign_key_check")
    assert set(re.findall(r"ALTER TABLE (\w+)", MIGRATION)) == (
        set(schema_v26.PORTAL_COLUMNS) | schema_v26.LINE_TABLES
    )
    assert "setting_value='25-to-26'" in MIGRATION
    assert MIGRATION.rstrip().endswith("WHERE setting_key='schema-version' AND setting_value='25-to-26';")
    assert set(re.findall(r"ALTER TABLE (\w+)", V27)) == schema_v26.LINE_TABLES
    assert re.findall(r"DROP TABLE (\w+);", V27) == ["qd_eval_member", "qd_eval_project"]
    assert "setting_value='26-to-27'" in V27
    assert V27.rstrip().endswith("WHERE setting_key='schema-version' AND setting_value='26-to-27';")
    assert not any(name in SCHEMA for name in schema_v27.RETIRED)
    assert "business_line" not in SCHEMA[SCHEMA.index("CREATE TABLE qd_eval_agent"):]
    # Compare final column definitions and named constraints in the two DDL paths.
    for table in set(schema_v26.PORTAL_COLUMNS) | schema_v26.LINE_TABLES:
        target = SCHEMA.split("CREATE TABLE " + table + " (", 1)[1].split("\n)", 1)[0]
        target = target.replace("/*! COMMENT ", "COMMENT ").replace(" */", "")
        script = V27 if table in schema_v26.LINE_TABLES else MIGRATION
        changes = re.findall(r"ALTER TABLE " + table + r"\n([^;]+);", script)
        declared = {}
        for change in changes:
            for line in change.splitlines():
                line = line.strip().rstrip(",")
                if line.startswith(("MODIFY COLUMN ", "ADD COLUMN ")):
                    definition = line.split(" COLUMN ")[1]
                    declared[definition.split()[0]] = definition
                if line.startswith("ADD CONSTRAINT "):
                    assert line[4:] in target
                if line.startswith("ADD INDEX "):
                    name, cols = line[len("ADD INDEX "):].split(" ", 1)
                    assert f"CREATE INDEX {name} ON {table}{cols};" in SCHEMA
        for definition in declared.values():
            assert definition in target
    assert {path.name[:3] for path in (db.SQL_DIR / "migrations").glob("V*.sql")} == {"V26", "V27"}


def test_v26_historical_department_assignment(local_app):
    db.initialize()
    connection = db.connection()
    connection.execute("""INSERT INTO qd_source(id,edition,base_url,organization_id,credential_cipher,created_at)
                          VALUES ('src','test','https://example.invalid','org','fixture',CURRENT_TIMESTAMP)""")
    for identifier, code, name in [*TARGETS, ("other", "OTHER", "其他项目")]:
        connection.execute("""INSERT INTO qd_project(id,source_id,external_id,name,code,source_status,synced_at)
                              VALUES (?,'src',?,?,?,'',CURRENT_TIMESTAMP)""", (identifier, code, name, code))
        for category in ("Req", "Task", "Bug"):
            key = code + category
            connection.execute("""INSERT INTO qd_workitem(id,source_id,project_id,external_id,category,serial_number,
                                  subject,source_status,owner_name,content_hash,synced_at)
                                  VALUES (?,'src',?,?,?,'1','样例','open','QA','fixture',CURRENT_TIMESTAMP)""",
                               (key, identifier, key, category))
    start = MIGRATION.index("UPDATE qd_project SET department_id=")
    end = MIGRATION.index("ALTER TABLE qd_eval_agent")
    connection.executescript(MIGRATION[start:end])
    assert dict(connection.execute("SELECT code,department_id FROM qd_project")) == {
        "GTMS": "platform", "ELCU": "platform", "OTHER": None,
    }
    assert dict(connection.execute("SELECT id,department_id FROM qd_workitem")) == {
        code + category: None if code == "OTHER" else "platform"
        for code in ("GTMS", "ELCU", "OTHER") for category in ("Req", "Task", "Bug")
    }
    connection.execute("UPDATE qd_project SET department_id='hq' WHERE code='GTMS'")
    assert connection.execute("SELECT COUNT(*) FROM qd_workitem WHERE department_id='platform'").fetchone()[0] == 6
    assert not db.rows("PRAGMA foreign_key_check")


def test_manual_projects_and_department_uniqueness(local_app):
    db.initialize()
    conn = db.connection()
    assert not conn.execute("SELECT 1 FROM qd_role WHERE eval_permissions IS NOT NULL OR revision<>1").fetchall()
    insert = "INSERT INTO qd_project(id,name,code,source_status,department_id) VALUES (?,?,?,'',?)"
    conn.execute(insert, ("p", "测试", "QA", "hq"))
    conn.execute(insert, ("q", "测试", "QA_B", "industry"))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(insert, ("duplicate", "测试", "QA_C", "hq"))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(insert, ("duplicate-code", "另一个", "QA", "industry"))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(insert, ("bad", "测试", "QA_D", "missing"))
    assert db.one("SELECT source_id,external_id,synced_at,revision FROM qd_project WHERE id='p'") == {
        "source_id": None, "external_id": None, "synced_at": None, "revision": 1,
    }
    conn.executescript("""
        INSERT INTO qd_user(id,username,display_name,password_hash,role_code,created_at,updated_at)
        VALUES('u','test','测试','fixture','QA',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP);
    """)
    agent = """INSERT INTO qd_eval_agent(id,department_id,agent_key,name,owner_id,created_at,updated_at)
               VALUES(?,?,'crm','助手','u',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)"""
    conn.execute(agent, ("agent", "hq"))
    conn.execute(agent, ("agent2", "industry"))
    for target in ("hq", "missing", None):
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(agent, ("duplicate", target))
    assert not conn.execute("SELECT 1 FROM qd_business_line").fetchall()
    assert not conn.execute("PRAGMA foreign_key_check").fetchall()


@pytest.mark.parametrize(("old", "new"), [
    ("eval_permissions JSON", "eval_permissions TEXT"),
    ("department_revision INT NOT NULL DEFAULT 1", "department_revision INT NOT NULL DEFAULT 0"),
    ("source_id VARCHAR(36) /*! COMMENT '数据源 ID，", "source_id VARCHAR(36) NOT NULL /*! COMMENT '数据源 ID，"),
    ("uk_project_department_name UNIQUE (department_id, name)", "uk_project_department_name UNIQUE (name)"),
    ("idx_workitem_department ON qd_workitem(department_id, category, source_modified, id)",
     "idx_workitem_department ON qd_workitem(category)"),
    ("uk_eval_agent_department UNIQUE (department_id, agent_key)", "uk_eval_agent_department UNIQUE (agent_key)"),
    ("fk_project_department FOREIGN KEY (department_id) REFERENCES qd_department(id)",
     "fk_project_department FOREIGN KEY (department_id) REFERENCES qd_department(id) ON DELETE SET NULL"),
    ("idx_eval_revision_department ON qd_eval_revision(department_id, source_group, usage_code)",
     "idx_eval_revision_department ON qd_eval_revision(department_id, source_group)"),
    ("fk_eval_action_department FOREIGN KEY (department_id) REFERENCES qd_department(id)",
     "fk_eval_action_department FOREIGN KEY (department_id) REFERENCES qd_business_line(id)"),
    ("department_id VARCHAR(36) NOT NULL /*! COMMENT '所属部门 ID' */,\n    CONSTRAINT uk_eval_agent",
     "department_id VARCHAR(36) /*! COMMENT '所属部门 ID' */,\n    CONSTRAINT uk_eval_agent"),
    ("'schema-version', '27'", "'schema-version', '26-to-27'"),
    ("'schema-version', '27'", "'schema-version', '26'"),
])
def test_reject_department_contract_drift(local_app, old, new):
    assert old in SCHEMA
    db.connection().executescript(SCHEMA.replace(old, new))
    with pytest.raises(RuntimeError, match="database/README.md"):
        db.initialize()


def v26_schema():
    # Reconstruct the prior evaluation tables without maintaining another full schema.
    legacy = (db.SQL_DIR / "legacy/mysql/V25__agent_evaluation.sql").read_text(encoding="utf-8")
    schema = (SCHEMA[:SCHEMA.index("CREATE TABLE qd_dict_item")]
              + legacy[legacy.index("CREATE TABLE qd_dict_item"):legacy.rindex("UPDATE qd_setting")])
    for table in schema_v26.LINE_TABLES:
        start = schema.index("CREATE TABLE " + table + " (")
        end = schema.index("\n)", start)
        body = schema[start:end].replace("project_id VARCHAR(36) NOT NULL", "project_id VARCHAR(36)")
        cols = body.splitlines()
        i = next(i for i, line in enumerate(cols) if line.strip().startswith("UNIQUE"))
        cols.insert(i, "    business_line_id VARCHAR(36) NOT NULL,")
        block = MIGRATION.split("ALTER TABLE " + table + "\n")[-1].split(";")[0]
        constraints = [line.strip()[4:].rstrip(",") for line in block.splitlines() if "ADD CONSTRAINT" in line]
        schema = schema[:start] + "\n".join(cols) + ",\n    " + ",\n    ".join(constraints) + schema[end:]
    for (table, index), fields in schema_v26.V26_INDEXES.items():
        if index.endswith("_line"):
            schema += f"CREATE INDEX {index} ON {table}({','.join(fields.split())});\n"
    return schema + "INSERT INTO qd_setting VALUES ('schema-version','26');"


def test_v27_guards_and_department_backfill(local_app):
    conn = db.connection()
    conn.executescript(v26_schema())
    db.initialize()
    assert local_app.config["SCHEMA_VERSION"] == "26"
    conn.executescript('''
        INSERT INTO qd_user(id,username,display_name,password_hash,role_code,created_at,updated_at)
        VALUES ('u','owner','测试','fixture','QA',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP);
        INSERT INTO qd_business_line VALUES ('x','hq','客户','客户',1),('y','hq','销售','销售',1);
        INSERT INTO qd_eval_project(id,business_line_id,name,name_key,created_by,created_at,updated_at)
        VALUES ('proj','x','评测','评测','u',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP);
        INSERT INTO qd_eval_agent(id,project_id,business_line_id,agent_key,name,owner_id,created_at,updated_at)
        VALUES ('a','proj','x','crm','甲','u',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP),
               ('b',NULL,'y','crm','乙','u',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP);
        INSERT INTO qd_eval_revision(id,business_line_id,agent_id,kind,asset_key,version_no,title,stage,
            schema_version,body_json,content_hash,created_by,created_at,updated_at)
        VALUES ('r','x','a','build','a:default',1,'v1','published','1','{}','hash','u',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP);
        INSERT INTO qd_eval_action(id,business_line_id,action,target_kind,target_id,dedup_key,request_hash,state,
            detail_json,created_at) VALUES ('evt','x','create_project','project','proj','key','hash','done','{}',CURRENT_TIMESTAMP);
        CREATE TEMPORARY TABLE qd_v27_check (ready INT NOT NULL CHECK (ready=1));
    ''')
    guard = "INSERT INTO qd_v27_check" + V27.split("INSERT INTO qd_v27_check")[3].split(";")[0]
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(guard)
    conn.execute("UPDATE qd_eval_agent SET agent_key='crm2' WHERE id='b'")
    conn.execute("UPDATE qd_eval_revision SET agent_id='b'")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(guard)
    conn.execute("UPDATE qd_eval_revision SET agent_id='a'")
    conn.execute(guard)
    for table in schema_v26.LINE_TABLES:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN department_id VARCHAR(36)")
    conn.executescript(V27[V27.index("UPDATE qd_eval_agent SET"):V27.index("ALTER TABLE qd_eval_agent\n")])
    for table in schema_v26.LINE_TABLES:
        assert conn.execute(f"SELECT DISTINCT department_id FROM {table}").fetchall()[0][0] == "hq"
    assert conn.execute("SELECT target_id FROM qd_eval_action WHERE agent_id IS NULL").fetchone()[0] == "proj"
    assert conn.execute("SELECT COUNT(*) FROM qd_business_line").fetchone()[0] == 2
