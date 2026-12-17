"""Exercise the Flask API without a live service, business database or outgoing requests."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import json
import re
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

import pytest

from qa_diamond import create_app
from qa_diamond.auth import password_hash
from qa_diamond.db import api_value, execute, now, one, rows, transaction


PASSWORD = "AutomationTest123!"
CASE = dict(method="GET", path="/orders", expectedStatus=200, body="", defaults={})
SUCCESS = dict(actualStatus=200, durationMs=12, failure=None)


@pytest.fixture
def app():
    with TemporaryDirectory() as runtime:
        instance = create_app(dict(TESTING=True, RUNTIME_DIR=runtime, ADMIN_PASSWORD=PASSWORD))
        with instance.app_context(), transaction():
            execute("UPDATE qd_user SET must_change_password=FALSE WHERE username='admin'")
            for user, name in (("owner", "创建人"), ("peer", "同事")):
                execute("""
                    INSERT INTO qd_user(id,username,display_name,password_hash,role_code,must_change_password,
                                        created_at,updated_at)
                    VALUES(?,?,?,?,'QA',FALSE,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)
                """, user, user, name, password_hash(PASSWORD))
                execute("INSERT INTO qd_user_department VALUES (?,'platform')", user)
        yield instance


def csrf(client):
    token = client.get("/api/auth/csrf").json
    return {token["headerName"]: token["token"]}


def login(app, username):
    client = app.test_client()
    result = client.post("/api/auth/login", headers=csrf(client), json=dict(username=username, password=PASSWORD))
    assert result.status_code == 200
    return client


def call(client, method, path, data=None, expected=200):
    headers = {} if method == "GET" else csrf(client)
    result = client.open("/api/automation/" + path, method=method, json=data, headers=headers)
    assert result.status_code == expected, (method, path, result.status_code, result.json)
    return result.json


def test_session_csrf_and_v23_compatibility(app):
    assert app.test_client().get("/api/automation/catalog").status_code == 401
    owner = login(app, "owner")
    line = dict(departmentId="platform", name="交易")
    assert owner.post("/api/automation/business-lines", json=line).status_code == 403
    app.config["SCHEMA_VERSION"] = "23"
    for path in ("catalog", "scenes", "reports"):
        call(owner, "GET", path, expected=503)
    call(owner, "POST", "business-lines", line, 503)
    assert owner.get("/api/departments").status_code == 200


class Team:
    def __init__(self, app, name="交易", department="platform", creator="owner"):
        self.owner = login(app, creator)
        self.peer = login(app, "peer")
        self.line = call(self.owner, "POST", "business-lines", dict(departmentId=department, name=name))
        self.scope = dict(departmentId=department, businessLineId=self.line["id"])
        self.service = self.post("services", dict(name="订单服务"))["id"]

    def request(self, method, path, data=None, expected=200, *, user=None, **params):
        query = urlencode(self.scope | params)
        return call(user or self.owner, method, path + "?" + query, data, expected)

    def get(self, path, expected=200, **kwargs):
        return self.request("GET", path, expected=expected, **kwargs)

    def post(self, path, data, expected=200, **kwargs):
        return self.request("POST", path, data, expected, **kwargs)

    def put(self, path, data, expected=200, **kwargs):
        return self.request("PUT", path, data, expected, **kwargs)

    def env(self, name="DEV", **variables):
        return self.post("environments", dict(name=name, timeoutMs=4000, baseUrl="https://dev.example/api",
                                              variables=variables))

    def draft(self, name="查询订单", template=CASE, service=None):
        return self.post("cases", dict(name=name, serviceId=service or self.service, template=template))

    def approve(self, case):
        path = f"cases/{case['id']}/versions/{case['pendingVersion']['versionNo']}"
        revision = self.post(path + "/submit", dict(revision=case["revision"]))["revision"]
        return self.post(path + "/review", dict(revision=revision, decision="APPROVE"), user=self.peer)

    def publish(self, case):
        approved = self.approve(case)
        n = approved["pendingVersion"]["versionNo"]
        return self.post(f"cases/{case['id']}/versions/{n}/publish", dict(revision=approved["revision"]))

    def scene(self, *cases, name="订单回归"):
        return self.post("scenes", dict(name=name, caseIds=[item["id"] for item in cases]))


@pytest.fixture
def team(app):
    return Team(app)


def start_data(scene, env, key="start-1"):
    return dict(requestId=key, sceneRevision=scene["revision"], environmentId=env["id"],
                environmentRevision=env["revision"],
                expectedVersions=[dict(caseId=c["caseId"], versionNo=c["versionNo"]) for c in scene["cases"]])


def observations(scene, *values):
    return dict(state="COMPLETED", results=[dict(v, caseId=c["caseId"], versionNo=c["versionNo"])
                                           for c, v in zip(scene["cases"], values)])


def test_department_and_line_isolation(app, team):
    admin = login(app, "admin")
    for path in ("catalog", "cases", "reports", "services", "scenes"):
        call(admin, "GET", path, expected=400)
    call(admin, "GET", "cases?departmentId=platform", expected=400)
    env = team.env(tenant="visible")
    item = team.publish(team.draft())
    scene = team.scene(item)
    start = team.post("scenes/" + scene["id"] + "/executions", start_data(scene, env))
    # A grant for the parent does not grant access to its child. Administrators must also pick one scope.
    hidden = Team(app, department="engineering", creator="admin")
    hidden.env(tenant="other")
    hidden.draft()
    call(team.owner, "GET", "catalog?departmentId=engineering", expected=404)
    call(team.owner, "POST", "business-lines", dict(departmentId="engineering", name="测试"), 404)
    for path in ("catalog", "services", "cases", "scenes", "reports"):
        hidden.get(path, 404, user=team.owner)
        hidden.get(path, 404, user=admin, businessLineId=team.line["id"])
    other = Team(app, name="物流")
    other_env = other.env()
    assert call(team.owner, "GET", "catalog?departmentId=platform")["environments"] == []
    assert team.get("catalog")["environments"] == [env]
    assert other.get("catalog")["environments"] == [other_env]
    assert team.get("cases", user=admin)["total"] == 1
    for target in (other, hidden):
        assert target.get("reports")["actors"] == []
        assert target.get("scenes")["items"] == []
        target.get("cases/" + item["id"], 404)
        target.get("cases/" + item["id"] + "/versions/1", 404)
        target.get("scenes/" + scene["id"], 404)
        target.get("reports/" + start["id"], 404)
        target.put("executions/" + start["id"] + "/result", observations(scene, SUCCESS), 404)
        target.post("scenes", dict(name="其他", caseIds=[item["id"]]), 404)
        target.post("cases", dict(name="其他", serviceId=team.service, template=CASE), 404)
        target.put(f"environments/{env['id']}/services/{target.service}", dict(revision=1, variables={}), 404)
        team.put(f"environments/{env['id']}/services/{target.service}", dict(revision=1, variables={}), 404)
    with app.app_context(), transaction():
        execute("DELETE FROM qd_user_department WHERE user_id='owner'")
    team.get("reports/" + start["id"], 404)
    team.put("executions/" + start["id"] + "/result", observations(scene, SUCCESS), 404)


def test_review_rejection_history_authorisation_and_version_freeze(team):
    first = team.draft()
    assert first["pendingVersion"]["stage"] == "DRAFT" and first["activeVersion"] is None
    assert first["actions"] == ["EDIT", "SUBMIT"]
    base = "cases/" + first["id"]
    v1 = base + "/versions/1"
    new = dict(revision=1, serviceId=team.service, template=CASE)
    team.post(base + "/versions", new, 409)
    team.put(v1, new, 403, user=team.peer)
    team.post(v1 + "/publish", dict(revision=1), 409)
    team.post(v1 + "/submit", dict(revision=1), 403, user=team.peer)
    team.post(v1 + "/submit", dict(revision=1))
    assert not team.get(base)["actions"] and team.get(base, user=team.peer)["actions"] == ["REVIEW"]
    team.post(v1 + "/review", dict(revision=2, decision="APPROVE"), 403)
    team.post(v1 + "/review", dict(revision=2, decision="REJECT"), 400, user=team.peer)
    team.put(v1, dict(new, revision=2), 409)
    team.post(v1 + "/review", dict(revision=2, decision="REJECT", comment="修改路径\n请补充说明"), user=team.peer)
    team.post(v1 + "/submit", dict(revision=3), 409)
    updated = team.put(v1, dict(new, revision=3, template=dict(CASE, path="/v1")))
    assert updated["pendingVersion"]["stage"] == "DRAFT"
    approved = team.approve(updated)
    assert approved["pendingVersion"]["stage"] == "APPROVED"
    assert not team.get("cases", effectiveOnly=True)["items"]
    team.post("scenes", dict(name="回归", caseIds=[first["id"]]), 400)
    team.post(v1 + "/publish", dict(revision=6), 403, user=team.peer)
    team.put(v1, dict(new, revision=6), 409)
    published = team.post(v1 + "/publish", dict(revision=6))
    assert published["activeVersion"]["stage"] == "PUBLISHED"
    assert published["activeVersion"]["template"]["path"] == "/v1"
    assert published["activeVersion"]["reviewLog"][2]["comment"] == "修改路径\n请补充说明"
    assert published["activeVersion"]["reviewLog"][-2]["actorId"] == "peer"
    assert published["activeVersion"]["publishedAt"] > 0
    team.put(v1, dict(new, revision=7), 409)
    scene = team.scene(published)
    next_payload = dict(new, revision=7, template=dict(CASE, path="/v2"))
    second = team.post(base + "/versions", next_payload)
    team.post(base + "/versions", next_payload, 409)
    assert second["scenes"] == [dict(id=scene["id"], name=scene["name"])]
    assert team.get("cases", stage="DRAFT", q="v2")["total"] == 1
    assert team.get("cases", effectiveOnly=True, q="v2")["total"] == 0
    assert team.get("scenes/" + scene["id"])["cases"][0]["path"] == "/v1"
    active = team.publish(second)
    assert active["affectedSceneCount"] == active["replacedVersionNo"] == 1
    assert active["activeVersion"]["versionNo"] == 2
    assert active["history"] == [team.get(v1)] == [published["activeVersion"]]
    assert team.get("scenes/" + scene["id"])["cases"][0]["path"] == "/v2"
    team.get(base + "/versions/3", 404)


def test_concurrent_publish_and_start_are_serialised(app, team):
    approved = team.approve(team.draft())
    actor = login(app, "owner")
    path = f"cases/{approved['id']}/versions/1/publish?" + urlencode(team.scope)

    def publish(client):
        return client.post("/api/automation/" + path, headers=csrf(client), json={"revision": approved["revision"]})

    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(publish, [team.owner, actor]))
    assert sorted(r.status_code for r in responses) == [200, 409]
    case = team.get("cases/" + approved["id"])
    assert [event["action"] for event in case["activeVersion"]["reviewLog"]].count("PUBLISHED") == 1
    scene = team.scene(case)
    body = start_data(scene, team.env())

    def start(client):
        return team.post("scenes/" + scene["id"] + "/executions", body, user=client)

    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(start, [team.owner, actor])
    assert a["id"] == b["id"] and a["replayed"] != b["replayed"]
    assert team.get("reports")["total"] == 1


def test_search_catalog_revisions_and_scene_rules(team):
    line_path = "business-lines/" + team.line["id"]
    call(team.owner, "PUT", line_path, dict(name="交易线", revision=1))
    call(team.owner, "PUT", line_path, dict(name="旧", revision=1), 409)
    call(team.owner, "PUT", line_path, dict(name="旧", revision=2, departmentId="engineering"), 400)
    call(team.owner, "POST", "business-lines", dict(name="交易线", departmentId="platform"), 409)
    team.post("services", dict(name="订单服务"), 409)
    pay = team.post("services", dict(name="Pay_服务"))
    a, b = team.publish(team.draft()), team.publish(team.draft("核对"))
    team.post("cases", dict(name="核对", template=CASE, serviceId=pay["id"]), 409)
    c = team.publish(team.draft("支付", service=pay["id"]))
    for fields in ({"caseIds": []}, {"caseIds": [a["id"]] * 2}, {"caseIds": [a["id"]] * 31},
                   {"cases": [CASE], "service": "旧版"}, {"caseIds": [a["id"]], "environmentId": "old"}):
        team.post("scenes", dict(name="场景", **fields), 400)
    first = team.scene(b, c, a)
    assert [s["name"] for s in first["cases"]] == ["核对", "支付", "查询订单"]
    assert first["involvedServices"] == ["订单服务", "Pay_服务"]
    assert not first["environments"]
    team.scene(a, name="下单%")
    team.scene(c, name="扣款")
    team.post("scenes", dict(name=first["name"], caseIds=[b["id"]]), 409)
    result = team.get("scenes", serviceName="订单", pageSize=1)
    assert result["total"] == 2 and len(result["items"]) == 1
    assert team.get("scenes", sceneName="回归", serviceName="pay_")["items"][0]["id"] == first["id"]
    assert team.get("scenes", sceneName="%")["total"] == 1
    assert team.get("scenes", serviceName="_")["total"] == 2
    assert team.get("scenes", sceneName="扣", serviceName="订单")["total"] == 0
    order, = team.get("services", q="订单")["items"]
    assert order["caseCount"] == order["sceneCount"] == 2
    assert team.get("cases", serviceId=pay["id"])["total"] == 1
    team.put("services/" + pay["id"], dict(name="支付", revision=1))
    team.put("services/" + pay["id"], dict(name="过期", revision=1), 409)
    assert team.get("scenes", serviceName="pay")["total"] == 0
    assert team.get("scenes", serviceName="支付")["total"] == 2


def test_service_overrides_inherit_isolate_and_never_leak_in_snapshots(team, app):
    second = team.post("services", dict(name="支付服务"))["id"]
    dev = team.env(orderId="private-order", tenant="private-shop")
    uat = team.env("UAT", orderId="private-uat", tenant="private-tenant")
    config = f"environments/{dev['id']}/services/"
    override = dict(baseUrl="https://pay.example", variables={"key": "private-svc", "orderId": ".."}, revision=1)
    target = team.put(config + second, override)
    assert target["revision"] == 2 and target["serviceConfigs"][second]["baseUrl"] == override["baseUrl"]
    team.put(config + team.service, override, 409)
    target = team.put(config + team.service, dict(revision=2, baseUrl="", variables={"orderId": "private-id"}))
    assert target["serviceConfigs"][team.service].get("baseUrl") is None
    assert team.get("catalog")["environments"][1]["serviceConfigs"] == {}
    env_path = "environments/" + dev["id"]
    update = dict(revision=3, name="DEV", baseUrl="https://new.example", timeoutMs=1000, variables=dev["variables"])
    target = team.put(env_path, update)
    assert len(target["serviceConfigs"]) == 2
    team.put(env_path, dict(update, revision=4, serviceConfigs={}), 400)
    first = team.publish(team.draft(template=dict(
        CASE, path="/orders/{{orderId}}?tenant={{tenant}}&channel={{channel}}&fixed=private-value",
        defaults={"orderId": "../", "channel": "private-default"})))
    # The service-specific 'orderId' value is unsafe in a path, but only this other service uses it in JSON.
    pay = team.publish(team.draft("支付", dict(CASE, method="POST", body='{"id":"{{orderId}}","key":"{{key}}"}'), second))
    scene = team.scene(first, pay)
    path = "scenes/" + scene["id"] + "/executions"
    team.post(path, start_data(scene, dev), 409)
    missing = team.post(path, start_data(scene, uat), 400)
    assert "支付服务" in missing["message"] and "key" in missing["message"]
    assert team.get("reports")["total"] == 0
    launch = team.post(path, start_data(scene, target))
    finished = team.put(f"executions/{launch['id']}/result", observations(scene, SUCCESS, SUCCESS))
    assert finished["results"][0]["path"] == "/orders/{{orderId}}?tenant={{tenant}}&channel={{channel}}&fixed=***"
    assert finished["environmentRevision"] == 4
    assert finished["successRate"] == 100 and finished["result"] == "PASSED"
    target = team.put(config + second, dict(revision=4, baseUrl="", variables={}))
    assert list(target["serviceConfigs"]) == [team.service]
    team.post(path, start_data(scene, target, "other"), 400)
    with app.app_context():
        stored = one("SELECT snapshot_json FROM qd_api_report")["snapshot_json"]
        audits = json.dumps(rows("SELECT action_code,target_id FROM qd_audit"))
        for content in (stored, audits, json.dumps(finished)):
            assert "private-" not in content and ".example" not in content and "body" not in content
            assert "defaults" not in content and "variables_json" not in content


def test_invalid_parameter_forms_templates_and_expanded_paths(team):
    env = dict(name="DEV", variables={}, timeoutMs=5000, baseUrl="https://dev.example")
    for values in (None, [], {"1key": "a"}, {"a": 10}, {"a": "  "}, {"a": "X" * 501},
                   {"X" * 65: "a"}, {"a": "\n"}, {"v" + str(i): "ok" for i in range(51)}):
        team.post("environments", dict(env, variables=values), 400)
    for url in ("https://{{host}}.example/", "https://a|b", "https://<foo>", "https://a^b", "https://a/social?uid=1"):
        team.post("environments", dict(env, baseUrl=url), 400)
    raw = json.dumps(env).replace('"variables": {}', '"variables": {"id":"a","id":"b"}')
    response = team.owner.post("/api/automation/environments", query_string=team.scope,
                               data=raw, headers=csrf(team.owner), content_type="application/json")
    assert response.status_code == 400 and "重复" in response.json["message"]

    def invalid(**kwargs):
        team.post("cases", dict(name="bad", serviceId=team.service, template=dict(CASE, **kwargs)), 400)

    for path in ("/{{}}", "/{{9key}}", "/a/{{b}", "/a?{{key}}=1", "/x?x={{bad key}}",
                 "//foo", "/%2e", "/a#x", "/a/%252E%252E"):
        invalid(path=path)
    for body in ('{"{{key}}":1}', '{"a":"{{b"}', '{"a":{{b}}}'):
        invalid(method="POST", body=body)
    invalid(defaults={"unused": "x"})
    invalid(path="/{{a}}", defaults={"a": " "})
    invalid(method="GET", body="{}")
    invalid(method="CONNECT")
    assert team.get("cases")["total"] == 0
    valid = team.publish(team.draft(template=dict(CASE, path="/orders/{{orderId}}")))
    scene = team.scene(valid)
    for value in ("a/b", "..", "%2e", "a\\b"):
        bad_env = team.env("bad" + value, orderId=value)
        team.post("scenes/" + scene["id"] + "/executions", start_data(scene, bad_env), 400)
    assert team.get("reports")["total"] == 0


def test_only_current_preview_can_start_and_receipt_uses_frozen_snapshot(team):
    env = team.env()
    case = team.publish(team.draft())
    scene = team.scene(case)
    path = "scenes/" + scene["id"]
    start = path + "/executions"
    body = start_data(scene, env)
    team.post(path + "/reports", {"runs": []}, 400)
    for change in (dict(environmentId=[env["id"]]), dict(environmentIds=[env["id"]]),
                   dict(expectedVersions=[]), dict(expectedVersions=[{"caseId": case["id"], "versionNo": True}]),
                   dict(cases=[CASE]), dict(runs=[])):
        team.post(start, body | change, 400)
    team.post(start, dict(body, sceneRevision=0), 409)
    team.post(start, dict(body, environmentRevision=0), 409)
    assert team.get("reports")["total"] == 0
    launch = team.post(start, body)
    assert re.fullmatch(r"\d{12}-0001", launch["executionNo"]) and launch["state"] == "RUNNING"
    assert not launch["replayed"] and team.post(start, body) == dict(launch, replayed=True)
    team.post(start, dict(body, environmentId=team.env("UAT")["id"]), 409)
    team.publish(team.post("cases/" + case["id"] + "/versions", dict(
        serviceId=team.service, template=dict(CASE, expectedStatus=201), revision=case["revision"])))
    team.post(start, dict(body, requestId="stale"), 409)
    fresh = team.get(path)
    assert fresh["cases"][0]["versionNo"] == 2
    team.put("services/" + team.service, dict(name="新服务", revision=1))
    team.put(path, dict(revision=1, name="新场景", caseIds=[case["id"]]))
    team.put(path, dict(revision=1, name="再次编辑", caseIds=[case["id"]]), 409)
    team.post(start, start_data(fresh, env, "stale"), 409)
    finish = f"executions/{launch['id']}/result"
    data = observations(scene, dict(SUCCESS, expectedStatus=500, error="fake"))
    data.update(executor="冒名", passedCount=0, successRate=0, result="FAILED")
    team.put(finish, data, 403, user=team.peer)
    team.put(finish, observations(fresh, SUCCESS), 400)
    team.request("DELETE", path, {"revision": 2}, 403, user=team.peer)
    team.request("DELETE", path, {"revision": 1}, 409)
    team.request("DELETE", path, {"revision": 2})
    team.request("DELETE", "environments/" + env["id"], {"revision": 1}, 403, user=team.peer)
    team.request("DELETE", "environments/" + env["id"], {"revision": 1})
    result = team.put(finish, data)
    assert result["result"] == "PASSED" and result["successRate"] == 100
    assert result["name"] == scene["name"] and result["executor"] == "创建人"
    assert result["involvedServices"] == ["订单服务"]
    assert result["results"][0]["versionNo"] == 1 and result["results"][0]["expectedStatus"] == 200
    assert team.put(finish, data) == team.get("reports/" + launch["id"]) == result
    team.put(finish, observations(scene, dict(SUCCESS, durationMs=13)), 409)
    team.put(finish, dict(state="STOPPED"), 409)
    assert team.post(start, body)["replayed"]
    recreated = team.env()
    assert team.get("reports", environmentId=recreated["id"])["total"] == 0
    historical = team.get("reports", environmentId=env["id"])
    assert historical["total"] == 1
    assert dict(id=env["id"], name="DEV（历史）") in historical["environments"]
    assert team.get("reports", q="订单服务")["total"] == 1
    assert team.get("reports", q="新服务")["total"] == 0


def test_report_results_counts_filters_before_paging_and_interrupted_execution(team, app, monkeypatch):
    from qa_diamond import automation_executions
    at = now()
    monkeypatch.setattr(automation_executions, "now", lambda: at)
    dev, uat = team.env(), team.env("UAT")
    scene = team.scene(*[team.publish(team.draft(name)) for name in ("订单", "库存", "支付")])
    path = "scenes/" + scene["id"] + "/executions"
    fail = dict(SUCCESS, actualStatus=500)
    timeout = dict(SUCCESS, actualStatus=None, failure="TIMEOUT")
    network = dict(SUCCESS, actualStatus=None, failure="NETWORK")
    first = team.post(path, start_data(scene, dev))
    with app.app_context(), transaction():
        # Set the previous SQLite rowid without relying on AUTOINCREMENT semantics.
        execute("UPDATE qd_api_report SET run_order=9999 WHERE id=?", first["id"])
    partial = team.post(path, start_data(scene, uat, "partial"), user=team.peer)
    assert partial["executionNo"] == f"{at:%Y%m%d%H%M}-10000"

    def finish(run, *values, user=None):
        data = observations(scene, *values) if values else dict(state="STOPPED")
        return team.put("executions/" + run["id"] + "/result", data, user=user)

    report = finish(partial, SUCCESS, SUCCESS, timeout, user=team.peer)
    assert report["successRate"] == 66.67 and report["passedCount"] == 2 and report["result"] == "PARTIAL"
    assert finish(first, SUCCESS, SUCCESS, SUCCESS)["result"] == "PASSED"
    failed = finish(team.post(path, start_data(scene, dev, "failed")), timeout, network, fail)
    assert failed["result"] == "FAILED" and failed["successRate"] == 0
    assert len({r["error"] for r in failed["results"]}) == 3
    stopped = finish(team.post(path, start_data(scene, dev, "stop")))
    assert stopped == finish(stopped)
    assert stopped["state"] == "STOPPED" and stopped["result"] is stopped["successRate"] is None
    running = team.post(path, start_data(scene, dev, "pending"))
    page = team.get("reports", page=2, pageSize=1)
    assert page["counts"] == {"ALL": 5, "PASSED": 1, "FAILED": 1, "PARTIAL": 1}
    assert page["items"][0]["id"] == stopped["id"] and "results" not in page["items"][0]
    assert team.get("reports", state="COMPLETED")["total"] == 3
    assert team.get("reports", state="RUNNING")["items"][0]["id"] == running["id"]
    assert team.get("reports", state="INTERRUPTED")["total"] == 0
    filtered = team.get("reports", result="PARTIAL", actorId="peer", environmentId=uat["id"], serviceId=team.service)
    assert filtered["total"] == filtered["counts"]["ALL"] == 1
    assert filtered["items"][0]["id"] == partial["id"] and filtered["items"][0]["executor"] == "同事"
    assert team.get("reports", result="PASSED")["counts"]["ALL"] == 5
    assert team.get("reports", executionNo=partial["executionNo"])["total"] == 1
    assert team.get("reports", executionNo="202501010000-10000")["total"] == 0
    assert team.get("reports", q=partial["executionNo"])["total"] == 1
    assert team.get("reports", q="服务")["total"] == 5
    assert team.get("reports", **{"from": api_value(at), "to": api_value(at) + 1000})["total"] == 5
    team.get("reports", 400, **{"from": api_value(at), "to": api_value(at) - 1000})
    assert team.get("reports", to=api_value(at))["total"] == 0
    for params in (dict(state="FAILED"), dict(result="STOPPED"), dict(to="x"), dict(executionNo="bad")):
        team.get("reports", 400, **params)
    monkeypatch.setattr(automation_executions, "now", lambda: at + timedelta(seconds=132))
    assert team.get("reports", state="INTERRUPTED")["total"] == 1
    expired = team.get("reports/" + running["id"])
    assert expired["state"] == "INTERRUPTED" and expired["successRate"] is None
    team.put("executions/" + running["id"] + "/result", dict(state="STOPPED"), 409)
    team.put("executions/" + running["id"] + "/result", observations(scene, SUCCESS, SUCCESS, SUCCESS), 409)


def test_invalid_observations_and_atomic_writes(team, app, monkeypatch):
    from qa_diamond import automation_executions
    scene = team.scene(team.publish(team.draft()))
    env = team.env()
    run = team.post("scenes/" + scene["id"] + "/executions", start_data(scene, env))
    path = "executions/" + run["id"] + "/result"
    for item in (dict(SUCCESS, durationMs=-1), dict(SUCCESS, actualStatus=600), dict(SUCCESS, actualStatus=None),
                 dict(SUCCESS, durationMs=False), dict(SUCCESS, failure="TIMEOUT")):
        team.put(path, observations(scene, item), 400)
    team.put(path, dict(state="COMPLETED", results=[]), 400)
    team.put(path, dict(state="STOPPED", results=[SUCCESS]), 400)
    team.put(path, dict(state="OTHER"), 400)

    def fail_audit(*args):
        from qa_diamond.db import Problem
        raise Problem(409, "审核记录写入失败")

    monkeypatch.setattr(automation_executions, "audit", fail_audit)
    team.put(path, observations(scene, SUCCESS), 409)
    team.post("scenes/" + scene["id"] + "/executions", start_data(scene, env, "retry"), 409)
    assert team.get("reports", state="RUNNING")["total"] == team.get("reports")["total"] == 1
    with app.app_context():
        assert one("SELECT COUNT(*) AS n FROM qd_audit WHERE action_code='START_API_EXECUTION'")["n"] == 1
