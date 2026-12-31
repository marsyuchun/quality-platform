"""Exercise each business query through both HTTP contracts, on isolated fixture data only."""
import sqlite3
from contextlib import contextmanager
from unittest.mock import patch

from qa_diamond import db
from qa_diamond.db import execute, one, transaction
from test_automation import SUCCESS, Team, app, csrf, observations, start_data
from test_eval_execution import add_member, run, team


BOOTSTRAP = {"/api/auth/me", "/api/auth/csrf", "/api/system/info", "/api/health", "/actuator/health"}


def business_gets(app):
    return {rule.rule for rule in app.url_map.iter_rules()
            if "GET" in rule.methods and rule.rule not in BOOTSTRAP
            and not rule.rule.startswith(("/api/agent-eval/projects", "/api/agent-eval/business-lines"))}


def test_all_business_reads_have_explicit_post_queries(app):
    rules = list(app.url_map.iter_rules())
    assert BOOTSTRAP <= {r.rule for r in rules if "GET" in r.methods}
    reads = business_gets(app)
    assert len(reads) == 48
    assert {p + "/query" for p in reads} == {
        r.rule for r in rules if "POST" in r.methods and r.rule.endswith("/query")
    }


def signed_in(app, username="admin"):
    with app.app_context():
        user = one("SELECT id,auth_version FROM qd_user WHERE username=?", username)
    client = app.test_client()
    with client.session_transaction() as session:
        session.update(user_id=user["id"], auth_version=user["auth_version"], csrf="token")
    return client


@contextmanager
def only_session_writes():
    """Deny even a transient business write (including a new idempotency receipt)."""
    connect = db.connection

    def authorize(op, table, *args):
        if op in (sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_INSERT, sqlite3.SQLITE_DELETE) and table != "qd_session":
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    def guarded():
        conn = connect()
        conn.set_authorizer(authorize)
        return conn

    with patch.object(db, "connection", guarded):
        yield


def check_pairs(client, cases, prefix=""):
    """Check that each sample exercises a distinct, expected route, including static/dynamic overlaps."""
    app = client.application
    mapping = app.url_map.bind("localhost")
    expected = {p for p in business_gets(app)
                if (p.startswith(prefix) if prefix else not p.startswith(("/api/automation/", "/api/agent-eval/")))}
    headers = {**csrf(client), "Idempotency-Key": "query-must-not-be-a-command"}
    anonymous = app.test_client()
    anonymous_headers = csrf(anonymous)
    results = {}
    with only_session_writes():
        for path, fields in cases.items():
            rule, _ = mapping.match(path, method="GET", return_rule=True)
            expected.remove(rule.rule)
            post = path + "/query"
            # GET encodes booleans as strings and repeats entries for an array.
            params = {k: str(v).lower() if isinstance(v, bool) else v for k, v in fields.items()}
            before = client.get(path, query_string=params)
            assert before.status_code == 200, (path, before.json)
            denied = client.post(post, json=fields)
            assert (denied.status_code, denied.json["code"]) == (403, "FORBIDDEN"), path
            assert anonymous.post(post, headers=anonymous_headers, json=fields).status_code == 401, path
            after = client.post(post, json=fields, headers=headers)
            assert after.status_code == 200, (post, after.json)
            assert before.json == after.json, path
            results[path] = after.json
            invalid = client.post(post, headers=headers, json={**fields, "unsupportedFilter": "ignored?"})
            assert invalid.status_code == 400, (post, invalid.json)
            duplicate = client.post(post, headers=headers, content_type="application/json",
                                    data='{"departmentId":"platform","departmentId":"industry"}')
            assert duplicate.status_code == 400 and "重复" in duplicate.json["message"], path
    assert not expected
    return results


def test_portal_queries(app):
    with app.app_context(), transaction():
        execute("""INSERT INTO qd_source(id,edition,base_url,organization_id,credential_cipher,created_at)
                   VALUES('src','CENTRAL','https://example.invalid','org','unused',CURRENT_TIMESTAMP)""")
        execute("""INSERT INTO qd_project(id,source_id,external_id,name,code,source_status,synced_at,department_id)
                   VALUES('project','src','p','交易项目','P','',CURRENT_TIMESTAMP,'platform')""")
        execute("INSERT INTO qd_project_scope VALUES('project',1,0)")
        for key, status in (("Req", "进行中"), ("Bug", "处理中"), ("Task", "已完成")):
            execute("""INSERT INTO qd_workitem(id,source_id,project_id,external_id,category,serial_number,subject,
                       source_status,owner_name,content_hash,synced_at,department_id)
                       VALUES(?,'src','project',?,?,?,'订单',?,'测试','hash',CURRENT_TIMESTAMP,'platform')""",
                    key, key, key, key, status)
        execute("""INSERT INTO qd_job(id,name,kind,sync_mode,selected_projects,cron_expression,enabled,updated_at)
                   VALUES('job','历史任务','REQUIREMENT','FULL','[]','',FALSE,CURRENT_TIMESTAMP)""")
        execute("""INSERT INTO qd_run(id,batch_id,job_id,trigger_type,status,config_snapshot,scope_snapshot,
                   started_at,message) VALUES('run','batch','job','MANUAL','SUCCESS','{}','[]',CURRENT_TIMESTAMP,'完成')""")
        execute("""INSERT INTO qd_feishu_requirement_export(id,actor_id,document_token,table_id,target_name,project_id,
                   connector_revision,status,added_fields_json,created_at)
                   SELECT 'export',id,'doc','table1','测试','project',1,'SUCCESS','[]',CURRENT_TIMESTAMP
                   FROM qd_user WHERE username='admin'""")
    department = dict(departmentId="platform")
    scope = dict(department, projectId="project")
    client = signed_in(app)
    results = check_pairs(client, {
        "/api/roles": {},
        "/api/departments": {},
        "/api/users": dict(q="管理员", page=1, pageSize=2),
        "/api/dictionary-items": dict(type="评测维度", includeDisabled=True),
        "/api/projects": dict(department, q="交易", pageSize=5),
        "/api/projects/options": dict(department, scope="directory"),
        "/api/defects": dict(scope, q="订单", status="处理中"),
        "/api/requirements": dict(scope, status=["未开始", "进行中"], includeVersions=True, title="订单"),
        "/api/requirements/follow-query": scope,
        "/api/requirements/Req": department,
        "/api/defects/Bug": department,
        "/api/workitems/Task": department,
        "/api/runs": dict(jobId="job", status="SUCCESS"),
        "/api/runs/run": dict(projectPage=1),
        "/api/runs/run/logs": dict(pageSize=5),
        "/api/connectors/feishu": {},
        "/api/requirements/feishu/targets": {},
        "/api/requirements/feishu/exports/latest": {},
        "/api/requirements/feishu/exports/export": {},
    })
    assert results["/api/requirements"]["total"] == results["/api/defects"]["total"] == 1
    assert results["/api/requirements/feishu/exports/latest"]["id"] == "export"


def test_automation_queries(app):
    automation = Team(app)
    case = automation.publish(automation.draft())
    scene, env = automation.scene(case), automation.env()
    scene_path = "scenes/" + scene["id"]
    report = automation.post(scene_path + "/executions", start_data(scene, env))
    automation.put("executions/" + report["id"] + "/result", observations(scene, SUCCESS))
    scope = automation.scope
    case_path = "/api/automation/cases/" + case["id"]
    results = check_pairs(automation.owner, {
        "/api/automation/catalog": scope,
        "/api/automation/services": dict(scope, q="订单"),
        "/api/automation/cases": dict(scope, effectiveOnly=True, serviceId=automation.service),
        case_path: scope,
        case_path + "/versions/1": scope,
        "/api/automation/scenes": dict(scope, sceneName="回归", serviceName="订单"),
        "/api/automation/" + scene_path: scope,
        "/api/automation/reports": {**scope, "from": report["startedAt"], "executionNo": report["executionNo"],
                                    "result": "PASSED", "state": "COMPLETED", "environmentId": env["id"]},
        "/api/automation/reports/" + report["id"]: scope,
    }, prefix="/api/automation/")
    assert results["/api/automation/reports"]["total"] == 1


def test_evaluation_queries(team):
    call, app, agent_id = team
    first = run(team)
    replay = run(team, "replay", sourceBatchId=first["id"])
    trial = call("trials/" + first["trials"][0]["id"])
    with app.app_context(), transaction():
        execute("UPDATE qd_eval_revision SET asset_key=? WHERE id='case'", agent_id + ":MT01")
        operation = one("SELECT id FROM qd_eval_action WHERE action='start' AND target_id=?", first["id"])["id"]
    base = "/api/agent-eval/"
    agent = "/api/agent-eval/agents/" + agent_id
    department = dict(departmentId="platform")
    scope = dict(department, agentId=agent_id)
    batches = dict(scope, cursor="1", pageSize=1, mode="offline", versionNo="src")
    batch = base + "batches/" + first["id"]
    results = check_pairs(signed_in(app), {
        "/api/agent-eval/agents": dict(department, keyword="智能体"),
        agent: department,
        agent + "/versions": department,
        base + "cases": dict(scope, stage="published", cursor="0"),
        base + "assets/identity": dict(scope, keyword="identity"),
        base + "revisions/case": scope,
        base + "cases/MT01/versions/1": scope,
        base + "coverage": scope,
        base + "plans": dict(scope, pageSize=1),
        base + "batches": batches,
        base + "reports": batches,
        batch: scope,
        batch + "/report": scope,
        base + "trials/" + trial["id"]: scope,
        base + "judgements/" + trial["judgementId"]: scope,
        base + "reviews": batches,
        base + "issues": scope,
        base + "operations/" + operation: scope,
        base + "comparisons": dict(scope, baselineId=first["id"], candidateId=replay["id"]),
        base + "evidence/" + trial["evidence"][0]["id"]: scope,
    }, prefix="/api/agent-eval/")
    assert results[base + "revisions/case"]["stage"] == "published"
    assert "reportHash" not in results[base + "batches"]["items"][0]
    assert results[base + "reports"]["items"][0]["reportHash"] == first["reportHash"]


def test_queries_recheck_scope_and_revoked_departments(team):
    call, app, agent_id = team
    add_member(app)
    info = run(team)
    trial = call("trials/" + info["trials"][0]["id"])
    client = signed_in(app, "peer")
    headers = csrf(client)
    scope = dict(departmentId="platform", agentId=agent_id)
    base = "/api/agent-eval"
    evidence = base + "/evidence/" + trial["evidence"][0]["id"]
    for path, body, expected in [
        ("/api/users", {}, 403),
        ("/api/projects/options", {"scope": "directory"}, 403),
        ("/api/runs", {"jobId": "job"}, 403),
        ("/api/connectors/feishu", {}, 403),
        ("/api/requirements", dict(departmentId="industry"), 404),
        ("/api/automation/catalog", dict(departmentId="industry"), 404),
        (base + "/cases", dict(scope, businessLineId="other"), 400),
        (base + "/reviews", dict(scope, departmentId="industry"), 404),
        (evidence, dict(scope, agentId="other"), 404),
    ]:
        old = client.get(path, query_string=body)
        new = client.post(path + "/query", json=body, headers=headers)
        assert old.status_code == new.status_code == expected, (path, new.json)
        assert old.json["code"] == new.json["code"]
    assert client.post(evidence + "/query", json=scope, headers=headers).status_code == 200
    with app.app_context(), transaction():
        execute("DELETE FROM qd_user_department WHERE user_id='peer'")
    for path in [evidence, base + "/reviews"]:
        denied = client.post(path + "/query", json=scope, headers=headers)
        assert denied.status_code == 404 and "data" not in denied.json
