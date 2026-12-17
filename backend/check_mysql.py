"""Opt-in verification against a disposable local MySQL container."""
import argparse
from contextlib import contextmanager
from datetime import date, datetime
from functools import wraps
import itertools
import os
from pathlib import Path
import secrets
import subprocess
import time

import pymysql
from pymysql.constants import CLIENT
import pytest

import qa_diamond


ROOT = Path(__file__).resolve().parent
SQL = ROOT.parent / "database"
V22 = SQL / "legacy/mysql/V22__roles_departments_sessions.sql"
V23 = SQL / "migrations/V23__datetime_comments.sql"
V24 = SQL / "migrations/V24__api_automation.sql"


def docker(*args, **kwargs):
    return subprocess.check_output(["docker", *args], text=True, **kwargs).strip()


@contextmanager
def temporary_mysql():
    password = secrets.token_urlsafe(24)
    container = docker(
        "run", "--rm", "--pull=never", "-d", "--tmpfs", "/var/lib/mysql:rw",
        "-p", "127.0.0.1::3306", "-e", "MYSQL_ROOT_PASSWORD", "-e", "MYSQL_ROOT_HOST=%",
        "mysql:8.0.45", env={**os.environ, "MYSQL_ROOT_PASSWORD": password},
    )
    try:
        mapping = docker("port", container, "3306/tcp")
        assert mapping.startswith("127.0.0.1:")
        options = dict(host="127.0.0.1", port=int(mapping.split(":")[1]), user="root",
                       password=password, charset="utf8mb4", connect_timeout=2)
        for _ in range(90):
            try:
                db = pymysql.connect(**options, autocommit=True, client_flag=CLIENT.MULTI_STATEMENTS)
            except pymysql.OperationalError:
                time.sleep(1)
            else:
                with db, db.cursor() as cursor:
                    yield cursor, options
                return
        raise TimeoutError("临时 MySQL 未能启动")
    finally:
        docker("stop", container)


def load(cursor, path):
    cursor.execute(path.read_text(encoding="utf-8"))
    while cursor.nextset():
        pass


def create_database(cursor, name):
    # Match the original schema, including the collation of foreign key columns.
    cursor.execute(f"CREATE DATABASE {name} CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci")
    cursor.execute(f"USE {name}")


def describe(cursor):
    cursor.execute("SHOW TABLES")
    tables = [table for table, in cursor.fetchall() if table.startswith("qd_")]
    definitions = {}
    for table in tables:
        cursor.execute(f"SHOW CREATE TABLE `{table}`")
        definitions[table] = cursor.fetchone()[1]
    return definitions


def check_schema(cursor, tables, version):
    assert len(tables) == (39 if version == "24" else 32), tables
    cursor.execute("SELECT setting_value FROM qd_setting WHERE setting_key='schema-version'")
    assert cursor.fetchone() == (version,)
    cursor.execute("""SELECT data_type,COALESCE(datetime_precision,0),COUNT(*) FROM information_schema.columns
                      WHERE table_schema=DATABASE() AND LEFT(table_name,3)='qd_'
                        AND data_type IN ('date','datetime','timestamp')
                      GROUP BY data_type,COALESCE(datetime_precision,0)""")
    types = {(kind, precision): count for kind, precision, count in cursor.fetchall()}
    assert types == {("datetime", 0): 48 if version == "24" else 39, ("date", 0): 2}, types
    cursor.execute("""SELECT COUNT(*), SUM(data_type='json') FROM information_schema.columns
                      WHERE table_schema=DATABASE() AND LEFT(table_name,3)='qd_'""")
    assert cursor.fetchone() == ((325, 6) if version == "24" else (261, 0))
    if version == "24":
        cursor.execute("""SELECT column_type,column_key,extra FROM information_schema.columns
                          WHERE table_schema=DATABASE() AND table_name='qd_api_report' AND column_name='run_order'""")
        assert cursor.fetchone() == ("int unsigned", "PRI", "auto_increment")
        cursor.execute("""SELECT table_name, column_name FROM information_schema.columns
                          WHERE table_schema=DATABASE() AND is_nullable='YES'""")
        assert {(table, col) for table, col in cursor.fetchall()
                if table in qa_diamond.db.V24_COLUMNS} == qa_diamond.db.V24_NULLABLE
        cursor.execute("""SELECT constraint_name FROM information_schema.table_constraints
                          WHERE constraint_schema=DATABASE() AND constraint_type='CHECK'
                            AND table_name IN ('qd_api_case_version','qd_api_report') AND enforced='YES'""")
        assert {name for name, in cursor.fetchall()} == {
            "chk_api_case_version_stage", "chk_api_report_count", "chk_api_report_state",
        }
        cursor.execute("""SELECT referenced_table_name FROM information_schema.referential_constraints
                          WHERE constraint_schema=DATABASE() AND table_name='qd_api_report' AND delete_rule='SET NULL'""")
        assert {name for name, in cursor.fetchall()} == {"qd_api_scene", "qd_api_environment"}
        for table in qa_diamond.db.V24_COLUMNS:
            cursor.execute(f"SELECT COUNT(*) FROM {table}")
            assert cursor.fetchone() == (0,), table
    for catalog, field in (("tables", "table_comment"), ("columns", "column_comment")):
        cursor.execute(f"""SELECT DISTINCT table_name FROM information_schema.{catalog}
                           WHERE table_schema=DATABASE() AND COALESCE({field}, '')=''""")
        missing = {row[0] for row in cursor.fetchall()} & tables
        assert not missing, (catalog, missing)


def compare_flat_departments(cursor):
    for name, existing in (("flat_empty", False), ("flat_with_data", True)):
        create_database(cursor, name)
        load(cursor, SQL / "legacy/common/V1__business_schema.sql")
        load(cursor, SQL / "legacy/flat_departments_draft.sql")
        if existing:
            cursor.execute("""INSERT INTO qd_department(id,name,name_key,created_at) VALUES
                              ('main','总部','总部',3), ('test','测试','测试',4)""")
            cursor.execute("""INSERT INTO qd_user(id,username,display_name,password_hash,role_code,created_at,updated_at)
                              VALUES('qa','qa1','测试成员','fixture','QA',1,2)""")
            cursor.execute("INSERT INTO qd_user_department VALUES ('qa','test')")
        load(cursor, SQL / "legacy/upgrade_department_tree.sql")
        cursor.execute("SELECT id,parent_id FROM qd_department")
        tree = dict(cursor.fetchall())
        if existing:
            assert tree == {"main": None, "test": "main"}
            cursor.execute("SELECT department_id FROM qd_user_department WHERE user_id='qa'")
            assert cursor.fetchone() == ("test",)
        else:
            assert tree == {"hq": None, "platform": "hq", "engineering": "platform", "industry": "hq"}
        cursor.execute("""SELECT COUNT(*) FROM information_schema.key_column_usage WHERE table_schema=DATABASE()
                       AND table_name='qd_department' AND referenced_table_name='qd_department'""")
        assert cursor.fetchone() == (1,)


def seed_v21(cursor):
    # UTC 2024-02-28 16:00:00.999 becomes 2024-02-29 00:00:00 in Shanghai.
    cursor.execute("""INSERT INTO qd_user(id,username,display_name,password_hash,role_code,
                          must_change_password,auth_version,created_at,updated_at,locked_until)
                      VALUES ('example','example','测试用户','fixture','QA',FALSE,7,
                              1709135999999,1709136000999,1709136001999)""")
    cursor.execute("""INSERT INTO qd_source(id,edition,base_url,organization_id,credential_cipher,created_at)
                      VALUES ('s','test','https://example.invalid','org','fixture',1709136000999)""")
    cursor.execute("""INSERT INTO qd_project(id,source_id,external_id,name,code,source_status,source_modified,synced_at)
                      VALUES ('p','s','test','项目','P','active',0,1709136000999)""")
    cursor.execute("INSERT INTO qd_user_project VALUES ('example','p')")
    cursor.execute("""INSERT INTO qd_workitem(id,source_id,project_id,external_id,category,serial_number,
                          subject,source_status,owner_name,source_modified,content_hash,synced_at,planned_finish)
                      VALUES ('w','s','p','w1','Req','REQ-1','需求','open','QA',1709136000999,
                              'fixture',1709136001999,'2024-02-29')""")
    cursor.execute("""INSERT INTO qd_checkpoint(project_id,data_type,scope_version,watermark)
                      VALUES ('p','REQUIREMENT',5000000000,1709136000999)""")
    cursor.execute("INSERT INTO qd_execution_lock VALUES ('released','actor',0),('active','actor',1709136000999)")
    cursor.execute("""INSERT INTO qd_job(id,name,kind,sync_mode,selected_projects,cron_expression,updated_at)
                      VALUES ('job','历史','REQUIREMENT','FULL','[]','',1709136000999)""")
    cursor.execute("""INSERT INTO qd_run(id,batch_id,job_id,trigger_type,status,config_snapshot,scope_snapshot,started_at,message)
                      VALUES ('z','b','job','MANUAL','SUCCESS','{}','[]',1709136000001,''),
                             ('a','b','job','MANUAL','SUCCESS','{"updatedAfter":0}','[]',1709136000999,'')""")
    cursor.execute("""INSERT INTO qd_run_project(id,run_id,project_name,status,window_start,strategy,message)
                      VALUES ('legacy','z','历史','SUCCESS',0,'FULL',''), ('epoch','a','显式','SUCCESS',0,'FULL',''),
                             ('window','z','增量','SUCCESS',0,'REMOTE_MODIFIED_WINDOW','')""")
    cursor.execute("""INSERT INTO qd_run_log(id,run_id,logged_at,level_code,message)
                      VALUES ('z','a',1709136000001,'INFO',''),('a','a',1709136000999,'INFO','')""")
    # Reverse lexical ID order so sorting only by the second and ID gives the wrong answer.
    cursor.execute("""INSERT INTO qd_feishu_requirement_export(id,actor_id,document_token,table_id,target_name,
                          project_id,connector_revision,status,total,created_count,added_fields_json,created_at)
                      VALUES ('z','example','doc','tbl','表','p',9,'SUCCESS',3,2,'[]',1709136000001),
                             ('a','example','doc','tbl','表','p',9,'SUCCESS',5,4,'[]',1709136000999)""")


def check_migrated_data(cursor):
    midnight = datetime(2024, 2, 29)
    next_second = datetime(2024, 2, 29, 0, 0, 1)
    cursor.execute("""SELECT u.username,u.password_hash,u.enabled,u.must_change_password,u.auth_version,
                             u.created_at,u.updated_at,u.locked_until,u.password_expires_at,r.name,up.project_id
                      FROM qd_user u JOIN qd_role r ON r.code=u.role_code
                      JOIN qd_user_project up ON up.user_id=u.id WHERE u.id='example'""")
    assert cursor.fetchone() == ("example", "fixture", 1, 0, 7, datetime(2024, 2, 28, 23, 59, 59),
                                 midnight, next_second, None, "测试", "p")
    cursor.execute("SELECT source_modified,onboarded_at,synced_at FROM qd_project WHERE id='p'")
    assert cursor.fetchone() == (None, None, midnight)
    cursor.execute("SELECT source_modified,synced_at,first_synced_at,planned_finish FROM qd_workitem WHERE id='w'")
    assert cursor.fetchone() == (midnight, next_second, None, date(2024, 2, 29))
    cursor.execute("SELECT scope_version,watermark FROM qd_checkpoint WHERE project_id='p'")
    assert cursor.fetchone() == (5000000000, midnight)
    cursor.execute("SELECT lock_name,expires_at FROM qd_execution_lock")
    assert dict(cursor.fetchall()) == {"released": None, "active": midnight}
    cursor.execute("SELECT id,window_start FROM qd_run_project")
    epoch = datetime(1970, 1, 1, 8)
    assert dict(cursor.fetchall()) == {"legacy": None, "epoch": epoch, "window": epoch}
    for table, col in (("qd_run", "start_order"), ("qd_run_log", "log_order")):
        cursor.execute(f"SELECT id,{col} FROM {table}")
        assert dict(cursor.fetchall()) == {"z": 0, "a": 1}
    cursor.execute("""SELECT id,created_at,total,created_count,finished_at FROM qd_feishu_requirement_export
                      WHERE actor_id='example' ORDER BY created_at DESC,submit_order DESC,id DESC""")
    assert cursor.fetchall() == (("a", midnight, 5, 4, None), ("z", midnight, 3, 2, None))


def compare_upgrade(cursor, options):
    create_database(cursor, "fresh")
    load(cursor, SQL / "schema.sql")
    fresh = describe(cursor)
    check_schema(cursor, set(fresh), "24")
    create_database(cursor, "upgraded")
    migrations = list((SQL / "legacy" / "common").glob("V*.sql")) + list((SQL / "legacy" / "mysql").glob("V*.sql"))
    for path in sorted(migrations, key=lambda p: int(p.name[1:].split("_")[0])):
        if int(path.name[1:].split("_")[0]) <= 21:
            load(cursor, path)
    seed_v21(cursor)
    settings = dict(TESTING=True, DB_MODE="database", MYSQL=dict(options, database="upgraded"))
    with pytest.raises(RuntimeError, match="V23"):
        qa_diamond.create_app(settings)
    load(cursor, V22)
    with pytest.raises(RuntimeError, match="V23"):
        qa_diamond.create_app(settings)
    with pytest.raises(pymysql.MySQLError) as wrong_order:
        load(cursor, V24)
    assert wrong_order.value.args[0] == 3819
    cursor.execute("DROP TEMPORARY TABLE qd_v24_check")
    cursor.execute("SELECT COUNT(*) FROM qd_setting WHERE setting_key='security-lock'")
    assert cursor.fetchone() == (0,)
    load(cursor, V23)
    check_schema(cursor, set(describe(cursor)), "23")
    assert qa_diamond.create_app(settings).config["SCHEMA_VERSION"] == "23"
    check_migrated_data(cursor)
    load(cursor, V24)
    upgraded = describe(cursor)
    check_schema(cursor, set(upgraded), "24")
    assert fresh.keys() == upgraded.keys(), fresh.keys() ^ upgraded.keys()
    for table in fresh:
        assert fresh[table] == upgraded[table], (table, fresh[table], upgraded[table])
    check_migrated_data(cursor)
    for migration in (V22, V23, V24):
        with pytest.raises(pymysql.MySQLError) as error:
            load(cursor, migration)
        assert error.value.args[0] == 3819, error.value  # ER_CHECK_CONSTRAINT_VIOLATED
    assert describe(cursor) == upgraded
    check_migrated_data(cursor)
    app = qa_diamond.create_app(settings)
    assert app.config["SCHEMA_VERSION"] == "24"
    assert app.test_client().get("/actuator/health").status_code == 200
    check_migrated_data(cursor)
    print("MySQL 新库与 V21 → V22 → V23 → V24 的 39 张表、325 列定义一致，时间、授权、JSON 和版本保护通过。")


def main():
    parser = argparse.ArgumentParser(description="仅在用户明确授权后使用独立 Docker MySQL 做迁移验证。")
    parser.add_argument("--allow-local-mysql", action="store_true", required=True,
                        help="允许本次在本机启动临时 MySQL 容器并创建测试数据")
    parser.parse_args()
    with temporary_mysql() as (cursor, options):
        compare_upgrade(cursor, options)
        compare_flat_departments(cursor)
        print("MySQL 表和字段注释检查通过，旧部门升级保留原授权。")
        original = qa_diamond.create_app
        numbers = itertools.count()

        @wraps(original)
        def isolated_app(config):
            database = f"test_{next(numbers)}"
            create_database(cursor, database)
            load(cursor, SQL / "schema.sql")
            return original({**config, "DB_MODE": "database", "MYSQL": dict(options, database=database)})

        qa_diamond.create_app = isolated_app
        try:
            return pytest.main(["-q", "--tb=short", str(ROOT / "tests")])
        finally:
            qa_diamond.create_app = original


if __name__ == "__main__":
    raise SystemExit(main())
