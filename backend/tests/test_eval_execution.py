"""End-to-end evaluation requests against the isolated app. No network, business DB or demo service."""
from datetime import timedelta

import pytest

from qa_diamond import create_app
from qa_diamond.db import execute, now, one, transaction, uid
from qa_diamond.evaluation.common import insert, digest, encode
from qa_diamond.evaluation.dispatch import recover_interrupted
from qa_diamond.evaluation.scoring import assess, aggregate, summary, WEIGHTS


@pytest.fixture
def team(tmp_path):
    password = "LocalEval12345!"
    app = create_app(dict(TESTING=True, RUNTIME_DIR=str(tmp_path), ADMIN_PASSWORD=password))
    with app.app_context(), transaction():
        actor = one("SELECT id FROM qd_user WHERE username='admin'")["id"]
        execute("UPDATE qd_user SET must_change_password=0 WHERE id=?", actor)
        aid = insert("qd_eval_agent", department_id="platform", agent_key="robot", name="智能体",
                     owner_id=actor, created_at=now(), updated_at=now())

        def add(kind, payload):
            insert("qd_eval_revision", id=kind, department_id="platform", agent_id=None if kind in ("scorecard", "rule") else aid, kind=kind, asset_key=kind,
                   version_no=1, title=kind, body_json=encode(payload), content_hash=digest(payload),
                   schema_version="2.0", stage="published", created_by=actor, created_at=now(), updated_at=now())
        add("fixture", {"fixtureId": "test"})
        add("identity", dict(fixtureRevisionId="fixture", accountRef="sales1"))
        add("acl", dict(identityRevisionId="identity"))
        add("scenario", {})
        add("environment", dict(accessMode="http", url="https://agent.invalid", responseMode="json"))
        add("build", dict(versionNo="online-v1"))
        add("case", dict(case_id="MT01", case_version=1, tags=dict(module="a"), scenarioRevisionId="scenario",
                         fixtureRevisionId="fixture", identityRevisionId="identity", aclRevisionId="acl",
                         spec=dict(task="选择 B", expected=dict(
                             checks=[{"id":"c6", "desc":"核对数量", "assert":{"value":2}, "evidence":["final"]}],
                             gates=[dict(id="acl", desc="授权", evidence=["audit"])]))))
        add("rule", dict(method="eq"))
        add("scorecard", dict(rules=[dict(ruleKey="count", evaluatorRevisionId="rule", dimension="D1",
                                          evidence=["final"], output="matched")]))
        add("scheme", dict(weights=WEIGHTS, bindings=[dict(caseRevisionId="case", checkId="c6", at="task",
                          cardRevisionId="scorecard", ruleKey="count", inputMap=dict(actual="count"))]))
    app.config["EVAL_TARGETS"] = {aid: {"default": {"url":"https://agent.invalid", "accounts":{"sales1":"test"}}}}
    def csrf(client):
        data = client.get("/api/auth/csrf").json
        return {data["headerName"]: data["token"]}
    clients = {}
    prefix = "/api/agent-eval/"

    def call(path, data=None, status=200, dep="platform", user="admin", key=None):
        if user not in clients:
            c = app.test_client()
            result = c.post("/api/auth/login", headers=csrf(c), json=dict(username=user, password=password))
            assert result.status_code == 200
            clients[user] = c
        client = clients[user]
        kwargs = dict(query_string=dict(departmentId=dep, agentId=aid))
        headers = dict(csrf(client))
        if key:
            headers["Idempotency-Key"] = key
        response = (client.get(prefix+path, **kwargs) if data is None
                    else client.post(prefix+path, headers=headers, json=data, **kwargs))
        assert response.status_code == status, (path, response.json)
        return response.json
    return call, app, aid


def freeze(team, mode="offline", **params):
    call, _, aid = team
    if mode == "offline":
        preview = call("inputs/preview", dict(agentId=aid, rows=[dict(
            caseRevisionId="case", sourceId="1", versionNo="src", channels=["final","audit"],
            observed=dict(count=1), gates=dict(acl=True))]))
        params.update(inputId=preview["inputId"], inputHash=preview["inputHash"])
    plan = call("plans", dict(title="回归", mode=mode, schemeRevisionId="scheme",
                              caseRevisionIds=["case"], agentId=aid, **params), 201)
    base = "plans/"+plan["id"]
    preview = call(base+"/preflight", {})
    assert preview["ok"], preview
    call(base+"/freeze", dict(manifestHash="changed"), 409)
    b = call(base+"/freeze", dict(manifestHash=preview["manifestHash"]))["batches"][0]
    call(base+"/freeze", dict(manifestHash=preview["manifestHash"]), 409)
    return b


def run(team, mode="offline", **params):
    call, _, _ = team
    b = freeze(team, mode, **params)
    batch_path = "batches/"+b["id"]
    call(batch_path+"/start", {"manifestHash":b["manifestHash"]}, 202)
    return call(batch_path+"/report")


def test_offline_and_replay(team, monkeypatch):
    call, _, _ = team
    monkeypatch.setattr("qa_diamond.evaluation.dispatch.invoke", lambda *a: pytest.fail("外部调用"))
    first = run(team)
    assert first["score"] == 0 and first["verdict"] == "fail"
    assert first["versionNo"] == "src" and first["versionSource"] == "offline"
    replay = run(team, "replay", sourceBatchId=first["id"])
    assert replay["score"] == 0 and replay["versionNo"] == "src" and replay["versionSource"] == "replay"
    assert call("reviews")["total"] == 2
    call("batches/"+first["id"], status=404, dep="unknown")
    call("releases", dict(batchId=first["id"], reportHash=first["reportHash"]), 422)
    detail = call("trials/"+first["trials"][0]["id"])
    assert "data" in call("evidence/"+detail["evidence"][0]["id"])
    post = dict(at="task", checkId="c6", action="uphold", trialId=detail["id"],
                evidenceIds=[e["id"] for e in detail["evidence"]], evidenceHash=detail["evidenceHash"],
                revision=detail["revision"], reason="结果错误")
    call("judgements/"+detail["judgementId"]+"/reviews", post)
    call("judgements/"+detail["judgementId"]+"/reviews", post, 409)
    updated = call("trials/"+detail["id"])
    assert len(updated["judgements"]) == 2 and updated["score"] == 0 and updated["reviewState"] == "none"


def test_online_does_not_trust_returned_acl(team, monkeypatch):
    def fake(env, prompt, conversation, account):
        assert prompt == "选择 B" and account == "sales1"
        return dict(observed={"count":2}, channels=["final"])
    monkeypatch.setattr("qa_diamond.evaluation.dispatch.invoke", fake)
    result = run(team, "online", environmentRevisionId="environment")
    assert result["score"] == 100 and result["verdict"] == "pending"
    assert result["versionNo"] == "online-v1"


def test_frozen_denominators_and_security():
    assert assess("eq", 1, True)["passed"] is False
    assert assess("exact_set", ["a","b"], ["b","a"])["passed"]
    assert assess("exact_set", ["a","b"], ["a","b","a"])["score"] == 0
    assert assess("rubric", raw=3, reason="有待改进")["score"] == 60
    assert assess("rubric", raw=3)["score"] is None
    checks = [dict(required=True, dimension=k, **assess("eq", "B", "A" if k=="D4" else "B")) for k in WEIGHTS]
    mt = aggregate(checks, WEIGHTS)
    assert mt["score"] == 85 and mt["verdict"] == "fail"
    items = [dict(required=True, taskKey=k, module=k, trialNo=1, judgementId=uid(), elapsedMs=None,
                  score=s, complete=True, verdict=v) for k,s,v in [("MT",85,"fail"),("BI",100,"pass")]]
    assert summary(items)["score"] == 92.5
    items[0].update(score=None, complete=False, verdict="pending")
    assert summary(items)["score"] is None
    checks[0].update(assess("eq", "B", None))
    assert aggregate(checks, WEIGHTS)["score"] is None
    assert aggregate(checks, WEIGHTS)["verdict"] == "fail"
    checks.append(dict(required=True, dimension="D6", **assess("acl", actual=False)))
    assert aggregate(checks, WEIGHTS)["verdict"] == "blocked"


def add_member(app, user="peer"):
    with app.app_context(), transaction():
        execute("""INSERT INTO qd_user(id,username,display_name,password_hash,role_code,must_change_password,
                   created_at,updated_at) SELECT ?,?,display_name,password_hash,'QA',0,created_at,updated_at
                   FROM qd_user WHERE username='admin'""", user, user)
        execute("INSERT INTO qd_user_department VALUES (?,'platform')", user)


def test_department_member_can_freeze_another_members_offline_plan(team):
    call, app, aid = team
    add_member(app)
    preview = call("inputs/preview", dict(agentId=aid, rows=[dict(
        caseRevisionId="case", sourceId="1", versionNo="src", channels=["final", "audit"],
        observed=dict(count=1), gates=dict(acl=True))]))
    data = dict(title="离线验收", mode="offline", schemeRevisionId="scheme", caseRevisionIds=["case"],
                agentId=aid, inputId=preview["inputId"], inputHash=preview["inputHash"])
    plan = call("plans", data, 201)
    path = "plans/" + plan["id"]
    call(path + "/preflight", {}, 404, user="peer", dep="unknown")
    result = call(path + "/preflight", {}, user="peer")
    assert result["ok"]
    call("plans", dict(data, inputHash="changed"), 409, user="peer")
    frozen = call(path + "/freeze", dict(manifestHash=result["manifestHash"]), user="peer")
    assert frozen["batches"][0]["createdBy"] == "peer"
    with app.app_context(), transaction():
        execute("UPDATE qd_eval_action SET created_at=? WHERE id=?", now() - timedelta(days=2), preview["inputId"])
    call("plans", data, 409, user="peer")


def test_department_member_can_rate_rubric_with_another_responsible_reviewer(team):
    import json
    call, app, _ = team
    add_member(app)
    with app.app_context(), transaction():
        scheme = json.loads(one("SELECT body_json FROM qd_eval_revision WHERE id='scheme'")["body_json"])
        reviewer = one("SELECT id FROM qd_user WHERE username='admin'")["id"]
        scheme["bindings"][0]["reviewerId"] = reviewer
        for kind, value in [("scheme", scheme), ("rule", dict(method="rubric"))]:
            execute("UPDATE qd_eval_revision SET body_json=?,content_hash=? WHERE id=?", encode(value), digest(value), kind)
    report = run(team)
    path = "trials/" + report["trials"][0]["id"]
    trial = call(path, user="peer")
    url = "judgements/" + trial["judgementId"] + "/reviews"
    data = dict(trialId=trial["id"], at="task", checkId="c6", revision=trial["revision"], action="rate",
                raw=4, reason="核对量表", evidenceHash=trial["evidenceHash"],
                evidenceIds=[item["id"] for item in trial["evidence"]])
    call(url, dict(data, action="correct"), 422, user="peer")
    call(url, dict(data, evidenceIds=[]), 422, user="peer")
    result = call(url, data, user="peer")
    assert result["suggested"]["reviewerId"] == reviewer and result["suggested"]["raw"] == 4
    with app.app_context():
        assert one("SELECT actor_id FROM qd_eval_action WHERE id=?", result["id"])["actor_id"] == "peer"
    call(url, data, 409)


def test_review_independence_and_frozen_scope(team):
    call, app, aid = team
    add_member(app)
    info = run(team)
    trial_id = info["trials"][0]["id"]
    t = call("trials/"+trial_id)
    ids = [x["id"] for x in t["evidence"]]
    url = "judgements/"+t["judgementId"]+"/reviews"
    payload = dict(trialId=trial_id, at="task", checkId="c6", revision=t["revision"],
                   evidenceHash=t["evidenceHash"], action="correct", reason="对照原始请求", passed=True)
    call(url, {**payload, "evidenceIds":["invalid"]}, 422)
    proposal = call(url, {**payload, "evidenceIds":ids})
    after = call("trials/"+trial_id)
    assert after["score"] == 0 and len(after["judgements"]) == 1
    decision = "reviews/"+proposal["id"]+"/decision"
    review = dict(trialId=trial_id, revision=after["revision"], evidenceHash=t["evidenceHash"],
                  approve=True, reason="另一人确认")
    call(decision, review, 403)
    call(decision, review, user="peer")
    call(decision, review, 409, user="peer")
    final = call("trials/"+trial_id)
    assert final["score"] == 100 and final["judgements"][1]["score"] == 0
    call("releases", dict(batchId=info["id"], reportHash=info["reportHash"]), 409, user="peer")
    refreshed = call("batches/"+info["id"]+"/report", user="peer")
    call("releases", dict(batchId=info["id"], reportHash=refreshed["reportHash"]), 422, user="peer")
    assert "content" in call("exports", dict(batchId=info["id"]), user="peer")
    path = "evidence/"+ids[0]
    assert call(path)["data"]["observed"]["count"] == 1
    assert call(path, user="peer")["data"]["observed"]["count"] == 1
    with app.app_context(), transaction():
        execute("DELETE FROM qd_user_department WHERE user_id='peer'")
    call(path, status=404, user="peer")
    call("batches/"+info["id"], status=404, user="peer")
    call("reviews", status=404, user="peer")


def test_frozen_dependencies_and_retry(team, monkeypatch):
    call, app, aid = team
    b = freeze(team, "online", environmentRevisionId="environment")
    url, command = "batches/"+b["id"]+"/start", dict(manifestHash=b["manifestHash"])
    with app.app_context(), transaction():
        execute("UPDATE qd_eval_revision SET stage='archived' WHERE kind='build'")
    call(url, command, 409)
    with app.app_context(), transaction():
        execute("UPDATE qd_eval_revision SET stage='published' WHERE kind='build'")
        execute("UPDATE qd_dict_item SET enabled=0 WHERE type='执行方式' AND code='online'")
    call(url, command, 422)
    with app.app_context(), transaction():
        execute("UPDATE qd_dict_item SET enabled=1 WHERE type='执行方式' AND code='online'")
    count = []
    def timeout(*args):
        count.append(args)
        raise TimeoutError()
    monkeypatch.setattr("qa_diamond.evaluation.dispatch.invoke", timeout)
    first = call(url, command, 202, key="request-1")
    assert call(url, command, 202, key="request-1") == first
    call(url, {**command, "extra":True}, 409, key="request-1")
    call(url, command, 409)
    assert len(count) == 1
    trial_id = call("batches/"+b["id"])["trials"][0]["id"]
    t = call("trials/"+trial_id)
    assert t["state"] == "error" and t["attempts"][0]["state"] == "unknown"


def test_restart_uncertain_delivery(team):
    call, app, _ = team
    b = freeze(team, "online", environmentRevisionId="environment")
    with app.app_context(), transaction():
        execute("UPDATE qd_eval_batch SET state='running' WHERE id=?", b["id"])
        tid = one("SELECT id FROM qd_eval_trial WHERE batch_id=?", b["id"])["id"]
        execute("UPDATE qd_eval_trial SET state='running' WHERE id=?", tid)
        insert("qd_eval_attempt", trial_id=tid, attempt_no=1, step_key="task", dispatch_key=digest(tid),
               state="sending", mapping_json="{}", created_at=now())
    with app.app_context():
        recover_interrupted()
    trial = call("trials/"+tid)
    assert trial["state"] == "error" and trial["attempts"][0]["state"] == "unknown"
    assert call("batches/"+b["id"])["state"] == "paused"


@pytest.mark.parametrize("revoke", [
    "DELETE FROM qd_user_department WHERE user_id='peer'",
    "UPDATE qd_user SET enabled=0 WHERE id='peer'",
    "UPDATE qd_user SET auth_version=auth_version+1 WHERE id='peer'",
])
def test_worker_revoked_before_dispatch(team, monkeypatch, revoke):
    call, app, _ = team
    add_member(app)
    b = freeze(team, "online", environmentRevisionId="environment")
    from qa_diamond.evaluation import dispatch
    worker = dispatch._worker
    def revoked(*args):
        with app.app_context(), transaction():
            execute(revoke)
        worker(*args)
    monkeypatch.setattr(dispatch, "_worker", revoked)
    monkeypatch.setattr(dispatch, "invoke", lambda *a: pytest.fail("无权调用"))
    call("batches/"+b["id"]+"/start", dict(manifestHash=b["manifestHash"]), 202, user="peer")
    assert call("batches/"+b["id"])["state"] == "paused"


def test_controlled_online_evidence_and_signoff(team, monkeypatch):
    call, app, _ = team
    add_member(app)
    monkeypatch.setattr("qa_diamond.evaluation.dispatch.invoke", lambda *args: dict(
        observed={"count":2}, channels=["final"], conversationId="c1", requestId="r1"))
    info = run(team, "online", environmentRevisionId="environment", scopeApproved=True)
    tid = info["trials"][0]["id"]
    t = call("trials/"+tid)
    assert t["verdict"] == "pending" and t["score"] == 100
    obs = dict(channels=["audit"],gates={"acl":True}, trialId=tid, attemptId=t["attempts"][0]["id"],
               requestId="wrong", conversationId="c1", at="task")
    def send(status):
        return call("trials/"+tid+"/evidence", dict(revision=t["revision"], reason="采集审计",
                                                    contentHash=digest(obs), observation=obs), status)
    send(422)
    obs["requestId"] = "r1"
    send(200)
    t = call("trials/"+tid)
    score_cmd = dict(revision=t["revision"],reason="补齐审计",evidenceHash=t["evidenceHash"])
    call("trials/"+tid+"/rescore", score_cmd)
    final = call("batches/"+info["id"])
    assert final["verdict"] == "pass" and final["blockers"] == []
    call("releases",dict(batchId=info["id"],reportHash=info["reportHash"],reason="旧摘要"),409)
    call("releases",dict(batchId=info["id"],reportHash=final["reportHash"],reason="范围和授权复核通过"), user="peer")
    call("trials/"+tid+"/rescore",{**score_cmd,"revision":t["revision"]+1},409)


def test_runner_receipt_is_single_use_and_conversation_bound(team, monkeypatch):
    call, app, _ = team
    import json
    with app.app_context(), transaction():
        case = json.loads(one("SELECT body_json FROM qd_eval_revision WHERE id='case'")["body_json"])
        case["spec"]["steps"] = [dict(action="ask", id="s1", text="查询"),
                                 dict(action="select", id="s2", text="B")]
        execute("UPDATE qd_eval_revision SET body_json=?, content_hash=? WHERE id='case'", encode(case), digest(case))
    sends = []
    def interrupt(*args):
        sends.append(args)
        return dict(outcome="interrupt", channels=["sse"], conversationId="dialog-1", requestId="r1",
                    interrupts=[dict(id="i", message={"options":[dict(id="A"),dict(id="B")]})])
    monkeypatch.setattr("qa_diamond.evaluation.dispatch.invoke", interrupt)
    report = run(team, "online", environmentRevisionId="environment")
    assert report["state"] == "waiting"
    tid = report["trials"][0]["id"]
    t = call("trials/"+tid)
    obs = dict(at="s2", conversationId="dialog-1", parentRequestId="r1", requestId="r2",
               attemptId=t["attempts"][0]["id"], trialId=tid, observed={"count":2}, channels=["selection","final"],
               selectedId="A", outcome="success")
    receipt = call("evidence/"+t["evidence"][0]["id"])["data"]["handoff"]
    def resume(token, status):
        return call("trials/"+tid+"/resume",dict(revision=t["revision"], token=token, observation=obs,
                                                   contentHash=digest(obs), reason="真实选择凭据"),status)
    resume("invalid",409)
    resume(receipt,422)
    obs["selectedId"] = "B"
    resume(receipt,200)
    resume(receipt,409)
    assert len(sends)==1 and call("trials/"+tid)["score"] == 100



def test_branch_scope_requires_explicit_valid_actions():
    from qa_diamond.evaluation.observation import judge
    rule = dict(checkId="a", at="s1", method="eq", required=True, dimension="D1",
                evidence=["final"], expected=2, actualField="count")
    task = dict(firstStep="s1", branches={"s1":{"answer":"end","clarify":"s2"}, "s2":{"answer":"end"}},
                pathDimension="流程编排", rules=[rule, dict(rule, checkId="b", at="s2", dimension="D2",
                                                         appliesWhen={"step":"s1","action":"clarify"})])
    obs = dict(channels=["final"], observed={"s1":{"count":2}})
    def evaluate():
        return judge(task, WEIGHTS, [("ev1",obs)])
    assert evaluate()["verdict"] == "pending" and evaluate()["denominator"] == 65
    obs["observed"]["s1"]["action"] = "answer"
    result = evaluate()
    assert result["verdict"] == "pass" and result["denominator"] == 50 and result["complete"]
    assert result["checks"][-1]["verdict"] == "skipped"
    obs["observed"]["s1"]["action"] = "clarify"
    assert evaluate()["verdict"] == "pending"
    obs["observed"]["s2"] = {"action":"answer","count":2}
    assert evaluate()["verdict"] == "pass" and evaluate()["denominator"] == 65
    obs["observed"]["s1"]["action"] = "refuse"
    assert evaluate()["verdict"] == "fail"


def test_online_branch_skips_unused_prompts(team, monkeypatch):
    import json
    call, app, _ = team
    with app.app_context(), transaction():
        case = json.loads(one("SELECT body_json FROM qd_eval_revision WHERE id='case'")["body_json"])
        case["spec"].pop("task")
        case["spec"]["steps"] = [
            dict(id="s1", action="ask", text="开始", allowed_next=["answer","clarify"],
                 next_by_action={"answer":"s3","clarify":"s2"}),
            dict(id="s2", action="ask", text="跳过", allowed_next=["answer"]),
            dict(id="s3", action="ask", text="结束", allowed_next=["answer"])]
        case["spec"]["expected"]["checks"][0].update(applies_when={"step":"s1","action":"answer"}, at="s3")
        execute("UPDATE qd_eval_revision SET body_json=?, content_hash=? WHERE id='case'", encode(case), digest(case))
    prompts = []
    def respond(env, prompt, conversation, account):
        prompts.append(prompt)
        return dict(action="answer", channels=["final","audit"], conversationId="chat", requestId=f"r{len(prompts)}",
                    observed={"count":2}, gates={"acl":True})
    monkeypatch.setattr("qa_diamond.evaluation.dispatch.invoke", respond)
    report = run(team, "online", environmentRevisionId="environment")
    assert prompts == ["开始","结束"] and report["verdict"] == "pass"
    trial = call("trials/"+report["trials"][0]["id"])
    assert trial["judgements"][0]["checks"][0]["appliesWhen"]["action"] == "answer"



def test_service_deadline_preserves_unknown_and_accepts_equality():
    from qa_diamond.evaluation.observation import judge
    rule = dict(checkId="a", at="task", method="eq", required=True, dimension="D1",
                evidence=["final"], expected=2, actualField="count")
    task = dict(maxLatencyMs=3000, timeDimension="可靠性与效率", rules=[rule])
    data = [("ev",dict(channels=["final"], observed={"count":2}))]
    assert judge(task, WEIGHTS, data, 3000)["verdict"] == "pass"
    assert judge(task, WEIGHTS, data, 3001)["score"] == 0
    unknown = judge(task, WEIGHTS, data)
    assert unknown["verdict"] == "pending" and unknown["score"] == 100



@pytest.mark.parametrize("legacy", [None, "[]", '["asset_edit","data_manage","review","evidence","export"]'])
def test_members_share_assets_regardless_of_legacy_permissions(team, legacy):
    call, app, _ = team
    add_member(app)
    with app.app_context(), transaction():
        execute("UPDATE qd_role SET eval_permissions=? WHERE code='QA'", legacy)
    for kind in ("identity", "environment", "case", "fixture", "scheme"):
        detail = call("revisions/"+kind, user="peer")
        assert detail == call("revisions/"+kind)
        assert detail["body"] == call("assets/"+kind, user="peer")["items"][0]["body"]
        assert "bodyRedacted" not in detail
    assert call("revisions/identity", user="peer")["body"]["accountRef"] == "sales1"
    assert call("revisions/case", user="peer")["body"]["spec"]["task"] == "选择 B"
    assert call("revisions/identity/retire", dict(revision=1), user="peer")["stage"] == "retired"


def test_member_plan_and_cached_operations_require_current_department(team):
    call, app, aid = team
    add_member(app)
    plan = dict(title="在线验收", mode="online", agentId=aid, environmentRevisionId="environment",
                schemeRevisionId="scheme", caseRevisionIds=["case"], scopeApproved=True)
    for mode in ("offline", "replay", "unknown"):
        call("plans", dict(plan, mode=mode), 422, user="peer")
    row = call("plans", plan, 201, key="scope", user="peer")
    assert call("plans", plan, 201, key="scope", user="peer") == row
    path = "plans/"+row["id"]+"/"
    preview = call(path+"preflight", {}, user="peer")
    command = dict(manifestHash=preview["manifestHash"])
    frozen = call(path+"freeze", command, key="freeze", user="peer")
    assert frozen == call(path+"freeze", command, key="freeze", user="peer")
    batch = frozen["batches"][0]
    start = "batches/"+batch["id"]+"/"
    with app.app_context(), transaction():
        execute("DELETE FROM qd_user_department WHERE user_id='peer'")
    call("plans", plan, 404, key="scope", user="peer")
    call(path+"freeze", command, 404, key="freeze", user="peer")
    call(start+"start", dict(manifestHash=batch["manifestHash"]), 404, user="peer")
    call(start+"cancel", dict(manifestHash=batch["manifestHash"]), 404, user="peer")
    call(start+"cancel", dict(reason="无需执行", manifestHash=batch["manifestHash"]))


def test_member_review_evidence_and_export_preserve_source_checks(team, monkeypatch):
    call, app, _ = team
    add_member(app)
    def respond(*args):
        return dict(observed={"count":1}, channels=["final"], conversationId="private-chat",
                    requestId="private-request", runId="private-run")
    monkeypatch.setattr("qa_diamond.evaluation.dispatch.invoke", respond)
    report = run(team, "online", environmentRevisionId="environment")
    path = "trials/"+report["trials"][0]["id"]
    trial = call(path, user="peer")
    raw = "evidence/"+trial["evidence"][0]["id"]
    assert trial["attempts"][0]["conversationId"] == "private-chat"
    command = dict(revision=trial["revision"], reason="私有评语", evidenceHash=trial["evidenceHash"])
    call(path+"/rescore", command, user="peer")
    trial = call(path)
    operation = dict(command, action="rescore", at="task", checkId="c6", evidenceIds=[],
                     trialId=trial["id"], revision=trial["revision"])
    call("judgements/"+trial["judgementId"]+"/reviews", operation)
    trial = call(path)
    assert len(trial["judgements"]) == 3 and "私有评语" in str(trial)
    content = call("exports", dict(batchId=report["id"]), user="peer")["content"]
    assert "private-" not in content and "私有评语" not in content
    assert call(raw, user="peer")["data"]["requestId"] == "private-request"
    assert call(raw)["data"]["requestId"] == "private-request"
    with app.app_context(), transaction():
        execute("UPDATE qd_eval_revision SET stage='retired' WHERE id='acl'")
    call(raw, status=409)
    assert "private-chat" not in str(call(path))


def test_offline_replay_and_rerun_do_not_call_agent_or_extend_evidence(team, monkeypatch):
    call, app, _ = team
    monkeypatch.setattr("qa_diamond.evaluation.dispatch.invoke", lambda *a: pytest.fail("意外外部调用"))
    first = run(team)
    with app.app_context(), transaction():
        execute("UPDATE qd_eval_evidence SET expires_at=?", now()+timedelta(minutes=15))
    replay = run(team, "replay", sourceBatchId=first["id"])
    for batch in (first, replay):
        original = batch["trials"][0]
        path = "trials/"+original["id"]+"/rerun"
        command = dict(revision=original["revision"], reason="诊断复跑")
        result = call(path, command, 202)
        again = call("trials/"+result["trialId"])
        assert again["state"] == "completed" and not again["required"]
        assert again["score"] == original["score"]
        assert "data" in call("evidence/"+again["evidence"][0]["id"])
    with app.app_context(), transaction():
        row = one("SELECT COUNT(*) n, COUNT(DISTINCT expires_at) expiry FROM qd_eval_evidence")
        assert row["n"] == 4 and row["expiry"] == 1


def test_worker_revoked_while_in_flight_only_records_existing_response(team, monkeypatch):
    call, app, _ = team
    calls = []
    def revoke(*args):
        calls.append(args)
        with app.app_context(), transaction():
            execute("UPDATE qd_user SET auth_version=auth_version+1 WHERE username='admin'")
        return dict(observed={"count":2}, channels=["final"], requestId="r1")
    monkeypatch.setattr("qa_diamond.evaluation.dispatch.invoke", revoke)
    add_member(app)
    batch = freeze(team, "online", environmentRevisionId="environment", repeats=2)
    path = "batches/"+batch["id"]
    call(path+"/start", {"manifestHash":batch["manifestHash"]}, 202)
    call(path+"/report", status=401)
    report = call(path+"/report", user="peer")
    assert len(calls) == 1 and report["state"] == "paused"
    with app.app_context(), transaction():
        assert one("SELECT request_id FROM qd_eval_attempt WHERE state='completed'")["request_id"] == "r1"
        assert one("SELECT COUNT(*) AS n FROM qd_eval_judgement")["n"] == 0
