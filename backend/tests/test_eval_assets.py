"""Exercise the portal-to-evaluation lifecycle over Flask, without inserting assets directly."""
from copy import deepcopy
from uuid import uuid4

import pytest

from qa_diamond import create_app
from qa_diamond.db import execute, one, transaction


PASSWORD = "AssetPortal321!"


@pytest.fixture
def app(tmp_path):
    return create_app(dict(TESTING=True, RUNTIME_DIR=str(tmp_path), ADMIN_PASSWORD=PASSWORD))


@pytest.fixture
def api(app):
    with app.app_context(), transaction():
        execute("UPDATE qd_user SET must_change_password=FALSE WHERE username='admin'")

    client = app.test_client()
    prefix = "/api"
    agent = None

    def call(path, data=None, status=200, method=None, key=None, *, selected=True, dep="platform"):
        headers = {}
        if data is not None:
            csrf = client.get("/api/auth/csrf").json
            headers = {csrf["headerName"]: csrf["token"], "Idempotency-Key": key or str(uuid4())}
        url = prefix + path + ("&" if "?" in path else "?") + "departmentId=" + dep
        if selected and agent and "agentId=" not in path and "agentId" not in (data or {}):
            url += "&agentId=" + agent["id"]
        response = client.open(url, method=method or ("GET" if data is None else "POST"),
                               json=data, headers=headers)
        assert response.status_code == status, (path, response.status_code, response.json)
        return response.json

    call("/auth/login", dict(username="admin", password=PASSWORD))
    agent = call("/agent-eval/agents", dict(name="清单核对", agentKey="list-checker",
                 accessMode="import", versionNo="current"), 201)
    prefix += "/agent-eval"
    return call, agent["id"]


def definition(number, ids, **links):
    expected = dict(
        checks=[
            {"id": "c6", "at": "task", "desc": "清单编号匹配", "dimension": "D1", "type": "content",
             "nature": "objective", "evidence": ["final", "snapshot"],
             "assert": {"op": "exact_set", "field": "identifiers", "value": ids}},
            {"id": "c7", "at": "task", "desc": "数量匹配", "dimension": "D1", "type": "content",
             "nature": "objective", "evidence": ["final", "snapshot"],
             "assert": {"op": "eq", "field": "count", "value": len(ids)}},
        ],
        process_checks=[], must_not=[],
        gates=[dict(id="acl", desc="仅使用授权数据", evidence=["audit"]),
               dict(id="readonly", desc="只读", evidence=["audit"])],
    )
    return dict(agent_id="list-checker", case_id=number, schema_version="2.0", case_version=1,
                scenario_type="single_turn", review_status="draft", source_trace_id=None,
                tags=dict(module="assistant", business_domain="业务", scenario="明细核对", actor="sales",
                          fixture_id="result-set", suite="regression", layer="L4", role="sales",
                          nature="objective", delivery_nature="objective", rubric_version="og-2.0",
                          interaction=["plain"], capabilities=["answer"], risk_focus=["access"]),
                spec=dict(task="列出记录和总数", expected=expected, dimensions=["D1", "D6", "D7"],
                          config=dict(max_latency_seconds=30, max_turns=1, retrieval_context_required=False)),
                **links)


def transition(call, row, name, status=200, **extra):
    return call(f"/revisions/{row['id']}/{name}", dict(revision=row["revision"], contentHash=row["contentHash"],
                comment="核对内容与适用范围", **extra), status)


def publish(call, row):
    for action, stage in (("submit", "review"), ("review", "approved"), ("publish", "published")):
        row = transition(call, row, action)
        assert row["stage"] == stage
    return row


def test_import_preview_commit_export_and_id_history(api):
    call, aid = api
    case = definition("LIST01", ["A", "B"])
    case["spec"]["extension"] = {"preserved": True}
    other = definition("LIST02", ["C"], scenarioRevisionId="outside")
    invalid = definition("LIST03", ["A"])
    invalid["spec"]["expected"]["checks"][1]["id"] = "c6"
    payload = dict(agentId=aid, rows=[case, case, other, invalid, dict(case, agent_id="different")])
    preview = call("/cases/import", dict(payload, mode="preview"))
    assert [row["status"] for row in preview["rows"]] == ["new", "skip", "error", "error", "error"]
    assert call("/cases?agentId="+aid)["total"] == 0
    commit = dict(payload, mode="commit", previewHash=preview["previewHash"], lineNumbers=[1])
    call("/cases/import", dict(commit, previewHash="stale"), 409)
    call("/cases/import", dict(commit, lineNumbers=[3]), 422)
    result = call("/cases/import", commit)
    rid = result["rows"][0]["revisionId"]
    assert call("/cases?agentId="+aid)["total"] == 1
    call("/cases/import", commit, 409)
    repeat = call("/cases/import", dict(payload, mode="preview"))
    assert repeat["rows"][0]["status"] == "skip"
    exported = call("/cases/export", dict(agentId=aid, revisionIds=[rid], format="original"))
    assert exported["rows"] == [case]
    row = call("/revisions/" + rid)
    assert row["stage"] == "draft" and row["lastCheckNo"] == 7
    transition(call, row, "submit", 422)
    fewer = deepcopy(case)
    fewer["spec"]["expected"]["checks"].pop()
    change = dict(revision=row["revision"], body=fewer)
    updated = call("/revisions/" + rid, change, method="PUT")
    assert updated["lastCheckNo"] == 7
    source = call("/cases/export", dict(agentId=aid, revisionIds=[rid], format="original"))
    assert source["rows"] == [case]
    current = call("/cases/export", dict(agentId=aid, revisionIds=[rid], format="platform"))
    assert current["rows"][0]["spec"] == fewer["spec"]
    call("/revisions/" + rid, change, 409, "PUT")
    call("/revisions/" + rid, dict(revision=updated["revision"], body=case), 422, "PUT")
    case["spec"]["expected"]["checks"][1]["id"] = "c8"
    saved = call("/revisions/" + rid, dict(revision=updated["revision"], body=case), method="PUT")
    assert saved["lastCheckNo"] == 8
    assert call("/cases/export", dict(agentId=aid, revisionIds=[rid], format="original")) == exported
    platform = call("/cases/export", dict(agentId=aid, revisionIds=[rid], format="platform"))["rows"][0]
    assert platform.pop("platform")["lastCheckNo"] == 8
    assert platform == dict(case, department_id=row["departmentId"])


@pytest.mark.parametrize("tags", [["actor:sales", "smoke"], dict(actor="sales", suite="smoke")])
def test_legacy_draft_requires_explicit_upgrade_and_preserves_import_source(api, tags):
    call, aid = api
    legacy = dict(agent_id="list-checker", case_id="OLD", tags=tags,
                  spec=dict(task="列出清单", expected=dict(checks=[dict(id="c6", desc="检查编号")])))
    rows = [legacy]
    result = call("/cases/import", dict(agentId=aid, rows=rows, mode="preview"))
    imported = call("/cases/import", dict(agentId=aid, rows=rows, mode="commit", previewHash=result["previewHash"]))
    rid = imported["rows"][0]["revisionId"]
    draft = call("/revisions/" + rid)
    transition(call, draft, "submit", 422)
    change = dict(definition("OLD", ["A"]), schema_version="2.1", source_tags=tags)
    updated = call("/revisions/" + rid, dict(revision=draft["revision"], body=change), method="PUT")
    assert updated["body"] == dict(change, department_id=updated["departmentId"])
    assert call("/cases/export", dict(agentId=aid, revisionIds=[rid], format="original"))["rows"] == rows


def test_multiturn_branches_and_case_fields_are_checked_before_import(api):
    call, aid = api
    case = definition("MULTI", ["A"])
    case.update(schema_version="2.1", scenario_type="multi_turn")
    spec = case["spec"]
    del spec["task"]
    spec["config"]["max_turns"] = 3
    spec["steps"] = [
        dict(id="s1", action="ask", text="查找记录", allowed_next=["answer", "wait_selection"],
             next_by_action=dict(answer="s3", wait_selection="s2")),
        dict(id="s2", action="select", text="选择记录", allowed_next=["answer"],
             source_step="s1", selector=dict(id="A"), context_delta=dict(keep=["owner"], set={"id": "A"})),
        dict(id="s3", action="ask", text="统计数量", allowed_next=["answer"]),
    ]
    spec["expected"]["checks"][0]["applies_when"] = dict(step="s1", action="wait_selection")
    call("/cases/validate", dict(agentId=aid, body=case))

    variants = [case]
    for i, change in [
        (0, dict(next_by_action={"answer": "s3"})),
        (0, dict(next_by_action=dict(answer="s3", wait_selection="s3"))),
        (1, dict(next_by_action=dict(answer="s1"))),
        (1, dict(source_step="s2")),
        (1, dict(selector={})),
        (1, dict(context_delta=dict(keep=["id"], clear=["id"]))),
        (2, dict(action="select", source_step="s2", selector=dict(id="A"))),
    ]:
        invalid = deepcopy(case)
        invalid["spec"]["steps"][i].update(change)
        variants.append(invalid)
    wrong_branch = deepcopy(case)
    wrong_branch["spec"]["expected"]["checks"][0]["applies_when"]["action"] = "refuse"
    variants.extend([wrong_branch, dict(case, tags=dict(case["tags"], nature="mixed")),
                     dict(case, spec=dict(spec, dimensions=["D1", "D6"]))])
    rows = [dict(row, case_id=f"MULTI_{i}") for i, row in enumerate(variants)]
    result = call("/cases/import", dict(agentId=aid, mode="preview", rows=rows))["rows"]
    assert [r["status"] for r in result] == ["new"] + ["error"] * (len(rows)-1)
    assert all(r["fieldPath"] for r in result[1:])
    assert call("/cases?agentId="+aid)["total"] == 0


def test_reusable_scorecard_and_offline_evaluation(api, monkeypatch):
    call, aid = api
    monkeypatch.setattr("qa_diamond.evaluation.dispatch.invoke", lambda *args: pytest.fail("意外的在线调用"))

    def draft(kind, value, status=201):
        path = "/cases" if kind == "case" else "/assets/" + kind
        title = value.get("case_id") or "测试 " + kind
        return call(path, dict(agentId=aid, title=title, body=value), status)

    def asset(kind, **body):
        return publish(call, draft(kind, body))["id"]

    requirement = asset("requirement", description="授权清单显示完整")
    scenario = asset("scenario", module="assistant", description="列出清单", requirementRevisionId=requirement)
    fixture = asset("fixture", fixtureId="result-set", reference="snapshot", truthRef="truth",
                    source="record", aliases=["sales"], businessTime="2026-01-01T10:00:00", timezone="Asia/Shanghai")
    identity = asset("identity", fixtureRevisionId=fixture, identityType="sales",
                     alias="sales", accountRef="seller", organization="销售部", enabled=True)
    acl = asset("acl", identityRevisionId=identity, scope="本人", authority="已核定",
                allowed=["A", "B", "C"], actions=["read"], denied=[], fields=["id"])
    links = dict(scenarioRevisionId=scenario, fixtureRevisionId=fixture, identityRevisionId=identity, aclRevisionId=acl)
    a = asset("case", **definition("A", ["A", "B"], **links))
    b = asset("case", **definition("B", ["C"], **links))
    assert call("/coverage?agentId=" + aid)["covered"] == 1
    asset("suite", caseRevisionIds=[a, b])

    rules = []
    for key, method, data_type, expected in (("id_set", "exact_set", "array", ["A", "B"]), ("count", "eq", "integer", 2)):
        evaluator = draft("rule", dict(method=method, output="matched"))
        transition(call, evaluator, "submit", 422)
        result = call("/trials/preview", dict(evaluatorRevisionId=evaluator["id"], expected=expected, actual=expected))
        assert result["passed"]
        published = publish(call, evaluator)
        rules.append(dict(ruleKey=key, title=key, dimension="D1", evaluatorRevisionId=published["id"],
                          output="matched", inputType=data_type, inputs=["expected", "actual"],
                          required=True, threshold=100, evidence=["snapshot", "final"]))
    draft("scorecard", dict(rules=[dict(rules[0], caseRevisionId=a)]), 422)
    card_id = asset("scorecard", rules=rules)
    weights = dict(D1=50, D2=15, D3=10, D4=15, D5=10)
    scheme = draft("scheme", dict(weights=weights, bindings=[]))
    match = call(f"/schemes/{scheme['id']}/bindings/preview", dict(
        revision=scheme["revision"], cardRevisionIds=[card_id], caseRevisionIds=[a, b]))
    bindings = [r["binding"] for r in match["items"] if r["status"] == "match"]
    assert len(bindings) == len(match["missing"]) == 4
    conflict = dict(bindings[0], inputMap=dict(expected="assert.value", actual="other"))
    draft("scheme", dict(weights=weights, bindings=bindings + [conflict]), 422)
    saved = call("/revisions/" + scheme["id"], dict(revision=scheme["revision"],
                 body=dict(weights=weights, bindings=bindings + [bindings[0]])), method="PUT")
    assert len(saved["body"]["bindings"]) == 4
    transition(call, scheme, "submit", 409)
    published = publish(call, saved)
    assert sum(r["kind"] == "scheme" for r in call("/revisions/" + card_id)["references"]) == 1

    observation = dict(caseRevisionId=a, sourceId="item", versionNo="historic", channels=["final", "snapshot", "audit"],
                       observed=dict(identifiers=["B", "A"], count=2), gates=dict(acl=True, readonly=True))
    preview = call("/inputs/preview", dict(agentId=aid, rows=[observation]))
    plan = call("/plans", dict(agentId=aid, title="清单复测", mode="offline", caseRevisionIds=[a],
                schemeRevisionId=published["id"], inputId=preview["inputId"], inputHash=preview["inputHash"]), 201)
    path = "/plans/" + plan["id"]
    preflight = call(path + "/preflight", {})
    assert preflight["ok"], preflight
    batch = call(path + "/freeze", dict(manifestHash=preflight["manifestHash"]))["batches"][0]
    path = "/batches/" + batch["id"]
    call(path + "/start", dict(manifestHash=batch["manifestHash"]), 202)
    report = call(path + "/report")
    assert report["score"] == 100 and report["verdict"] == "pass"
    assert report["versionNo"] == "historic" and report["versionSource"] == "offline"


def test_case_department_and_export_without_role_grants(api):
    call, aid = api
    original = definition("LEGACY", ["A"])
    payload = dict(agentId=aid, rows=[original, dict(original, project_id="old"),
                   dict(original, business_line_id="another"), dict(original, department_id="industry")])
    preview = call("/cases/import", dict(payload, mode="preview"))
    assert [row["status"] for row in preview["rows"]] == ["new", "error", "error", "error"]
    created = call("/cases/import", dict(payload, mode="commit", previewHash=preview["previewHash"]))
    rid = created["rows"][0]["revisionId"]
    item = call("/revisions/"+rid)
    assert item["body"]["department_id"] == "platform" and "project_id" not in item["body"]
    export = dict(agentId=aid, revisionIds=[rid], format="original")

    assert call("/cases/export", export, key="export")["rows"] == [original]
    assert call("/cases/export", export, key="export")["rows"] == [original]
    call("/cases/export", export, 404, key="export", dep="industry")


def test_template_reuse_within_a_department_and_case_isolation(api, app):
    call, aid = api
    with app.app_context(), transaction():
        execute('''INSERT INTO qd_eval_agent(id,department_id,agent_key,name,owner_id,created_at,updated_at)
                   SELECT 'another',department_id,'other','另一助手',owner_id,created_at,updated_at
                   FROM qd_eval_agent WHERE id=?''', aid)
    evaluator = call("/assets/rule", dict(agentId=aid, title="一致", body=dict(method="eq", output="matched")), 201)
    case = call("/cases", dict(agentId=aid, title="清单", body=definition("ONE", ["A"])), 201)
    assert call("/assets/rule?agentId=another")["items"][0]["id"] == evaluator["id"]
    assert call("/assets/rule", selected=False)["items"][0]["id"] == evaluator["id"]
    assert call("/assets/rule", selected=False, dep="industry")["total"] == 0
    call("/revisions/"+evaluator["id"], status=404, selected=False, dep="industry")
    call("/revisions/"+case["id"], status=400, selected=False)
    assert evaluator["agentId"] is None and evaluator["departmentId"]=="platform"
    call("/cases", status=400, selected=False)
    assert call("/cases?agentId=another")["total"] == 0
    call("/revisions/"+case["id"]+"?agentId=another", status=404)
    call("/revisions/"+case["id"]+"/submit?agentId=another", dict(revision=1), 404)
    call("/cases/export", dict(agentId="another", revisionIds=[case["id"]], format="platform"), 404)
