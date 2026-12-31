"""Reports are projections of immutable judgements, frozen trial counts and append-only review events."""
import csv
import io
import json

from flask import g

from ..queries import BATCH_FILTERS, EVAL_PAGE, EVAL_SCOPE, query_params, query_route
from ..db import Problem, api_value, execute, now, one, rows
from .common import action, body, check_selected_agent, digest, encode, scoped, text
from .dispatch import current_judgement, live, rescore, save_score, signed, unlocked, verify_sources
from .execution import batch, batch_info, bp, get_trial, list_batches, listing
from .observation import evidence, evidence_hash, require
from .scoring import aggregate, assess, summary


def _event(x):
    detail = json.loads(x["detail_json"])
    return dict(id=x["id"], parentId=x["parent_id"], action=x["action"], targetId=x["target_id"], userId=x["actor_id"],
                state=x["state"], createdAt=api_value(x["created_at"]), detail=detail)


def _events(department_id, target, key):
    return [_event(e) for e in rows("""SELECT * FROM qd_eval_action WHERE department_id=? AND target_kind=?
                                      AND target_id=? ORDER BY created_at,id""", department_id, key, target)]


def _trial_public(t, task, j):
    result = json.loads(j["result_json"]) if j else {}
    timed_out = (task.get("maxLatencyMs") is not None and t["elapsed_ms"] is not None
                 and t["elapsed_ms"] > task["maxLatencyMs"])
    return dict(id=t["id"], trialId=t["id"], batchId=t["batch_id"], taskKey=t["task_key"],
                caseId=task["caseId"], caseVersion=task["caseVersion"], caseRevisionId=task["caseRevisionId"],
                identityRevisionId=task["identityRevisionId"], module=task["module"],
                required=bool(t["required"]), trialNo=t["trial_no"], state=t["state"],
                evidenceState=t["evidence_state"], reviewState=t["review_state"], revision=t["revision"],
                elapsedMs=t["elapsed_ms"], timedOut=timed_out,
                judgementId=j["id"] if j else None, score=result.get("score"),
                complete=result.get("complete", False), verdict=result.get("verdict", "unrun"))


def report(b, detail=False):
    info = batch_info(b)
    m = b["manifest"]
    trial_rows = rows("""SELECT t.*,j.id AS jid,j.result_json,j.evidence_hash FROM qd_eval_trial t
                         LEFT JOIN qd_eval_judgement j ON j.trial_id=t.id AND j.judgement_no=(
                         SELECT MAX(judgement_no) FROM qd_eval_judgement WHERE trial_id=t.id)
                         WHERE t.batch_id=? ORDER BY t.task_key,t.trial_no""", b["id"])
    trials, snapshot = [], []
    for t in trial_rows:
        task = m["tasks"][t["task_key"]]
        j = dict(id=t["jid"], result_json=t["result_json"]) if t["jid"] else None
        snapshot.append([t["id"], t["revision"], t["jid"], t["evidence_hash"]])
        trials.append(_trial_public(t, task, j))
    stats = summary(trials)
    blockers = []
    if b["mode"] != "online":
        blockers.append("历史与离线结果不能签认为当前版本实测")
    if b["state"] != "completed":
        blockers.append("批次尚未完整执行")
    if not m["scopeApproved"]:
        blockers.append("缺少范围签认")
    if not stats["total"] or stats["verdict"] != "pass" or stats["evidenceRate"] != 1:
        blockers.append("必测未全部通过、证据不完整或存在违规")
    if any(t["reviewState"] == "pending" for t in trials):
        blockers.append("存在未完成的复核或补证")
    if _open_issues(b["department_id"], b["agent_id"]):
        blockers.append("仍有待处理问题")
    if b["mode"] == "online" and any(not t.get("scenarioRevisionId") for t in m["tasks"].values()):
        blockers.append("存在未绑定场景的用例")
    if not b["build_revision_id"] or not one("SELECT id FROM qd_eval_revision WHERE id=? AND stage='published'",
                                              b["build_revision_id"]):
        if b["mode"] == "online":
            blockers.append("智能体版本已变化")
    return {**info, **stats, "blockers": blockers, "signed": bool(signed(b)),
            "reportHash": digest([b["manifest_hash"], snapshot]),
            **(dict(trials=trials, weights=m["weights"], dimensions=m["dimensions"],
                    schemeRevisionId=m["schemeRevisionId"]) if detail else {})}


def _batch_page(department_id, present):
    data = listing(list_batches(department_id))
    data["items"] = [present(b) for b in data["items"]]
    return data


@query_route(bp, "/batches", BATCH_FILTERS)
@scoped()
def batches(department_id):
    return _batch_page(department_id, batch_info)


@query_route(bp, "/reports", BATCH_FILTERS)
@scoped()
def reports(department_id):
    return _batch_page(department_id, report)


@query_route(bp, "/batches/<batch_id>", EVAL_SCOPE)
@query_route(bp, "/batches/<batch_id>/report", EVAL_SCOPE)
@scoped()
def details(department_id, batch_id):
    b = batch(department_id, batch_id)
    return {**report(b, True), "history": _events(department_id, batch_id, "batch")}


def _result(judgement):
    return json.loads(judgement["result_json"])


def _readable_attempts(b, task, items):
    try:
        verify_sources(b, task)
    except Problem as exc:
        if exc.status in (404, 409):
            return set()
        raise
    return {x["attempt_id"] for x in items if not x["expires_at"] or x["expires_at"] > now()}


def _attempt(a, readable):
    out = dict(id=a["id"], step=a["step_key"], state=a["state"], sentAt=api_value(a["sent_at"]),
               elapsedMs=json.loads(a["mapping_json"]).get("elapsedMs"))
    if a["id"] in readable:
        out.update(conversationId=a["conversation_id"], requestId=a["request_id"], runId=a["run_id"])
    return out


def _trial(department_id, tid):
    b, t, task = get_trial(department_id, tid)
    judgements = rows("SELECT * FROM qd_eval_judgement WHERE trial_id=? ORDER BY judgement_no DESC", tid)
    items = evidence(tid)
    public = _trial_public(t, task, judgements[0] if judgements else None)
    readable = _readable_attempts(b, task, items)
    return {**public, "batch": batch_info(b), "evidenceHash": evidence_hash(items),
            "evidence": [dict(id=e["id"], attemptId=e["attempt_id"], origin=e["origin"], hash=e["content_hash"],
                              expired=bool(e["expires_at"] and e["expires_at"] <= now()),
                              **json.loads(e["metadata_json"])) for e in items],
            "attempts": [_attempt(a, readable)
                         for a in rows("SELECT * FROM qd_eval_attempt WHERE trial_id=? ORDER BY attempt_no", tid)],
            "history": _events(department_id, tid, "trial"),
            "judgements": [dict(id=j["id"], number=j["judgement_no"], previousId=j["previous_id"],
                                evidenceHash=j["evidence_hash"], createdAt=api_value(j["created_at"]),
                                reviews=_events(department_id, j["id"], "judgement"), **_result(j))
                           for j in judgements]}


@query_route(bp, "/trials/<trial_id>", EVAL_SCOPE)
@scoped()
def trial(department_id, trial_id):
    return _trial(department_id, trial_id)


@query_route(bp, "/judgements/<jid>", EVAL_SCOPE)
@scoped()
def judgement(department_id, jid):
    j = one("SELECT trial_id FROM qd_eval_judgement WHERE id=?", jid)
    require(j, "判定不存在", 404)
    return _trial(department_id, j["trial_id"])


def open_proposal(department_id, jid):
    return one("""SELECT a.* FROM qd_eval_action a WHERE a.action='review.propose' AND a.department_id=?
                  AND a.target_id=? AND NOT EXISTS(SELECT 1 FROM qd_eval_action r
                  WHERE r.parent_id=a.id AND r.action IN ('review.approve','review.reject'))""", department_id, jid)


@query_route(bp, "/reviews", BATCH_FILTERS)
@scoped()
def reviews(department_id):
    items = []
    for b in list_batches(department_id):
        for t in rows("SELECT * FROM qd_eval_trial WHERE batch_id=? AND review_state='pending'", b["id"]):
            j = current_judgement(t["id"])
            if not j:
                continue
            task = b["manifest"]["tasks"][t["task_key"]]
            proposal = open_proposal(department_id, j["id"])
            for c in json.loads(j["result_json"])["checks"]:
                if proposal and c["checkId"] != json.loads(proposal["detail_json"])["checkId"]:
                    continue
                if c["verdict"] == "skipped" or not proposal and (c["passed"] is True or c.get("reviewed")):
                    continue
                items.append({**_trial_public(t, task, j), "versionNo": b["manifest"]["versionNo"],
                              "title": b["title"], "check": c, "proposal": _event(proposal) if proposal else None})
    return listing(items)


def _locked(department_id, jid, data):
    tid = text(data.get("trialId"), "试验 ID", 36)
    b, t, task = get_trial(department_id, tid, True)
    unlocked(b)
    j = current_judgement(tid)
    require(j and j["id"] == jid and type(data.get("revision")) is int and t["revision"] == data["revision"],
            "判定已更新", 409)
    items = evidence(tid)
    require(data.get("evidenceHash") == evidence_hash(items), "证据已更新，请重新核对", 409)
    result = json.loads(j["result_json"])
    return b, t, task, j, items, result


def _correction(c, data):
    require(c["method"] not in ("path","latency"), "流程与耗时须按真实记录重新核验")
    require(c["verdict"] != "blocked" and not c["missing"], "缺证或确认违规不能直接改判")
    if c["method"] == "rubric":
        revised = assess("rubric", raw=data.get("raw"), reason=data["reason"], threshold=c.get("threshold"))
        require(revised["passed"] is not None and c["actual"] is not None, "需填写 0～5 分量表并核对评审对象")
    else:
        require(type(data.get("passed")) is bool and c["passed"] is not None and c["dimension"] != "D6",
                "仅可纠正有证据的客观误判")
        passed = data["passed"]
        revised = dict(passed=passed, score=100 if passed else 0, verdict="pass" if passed else "fail",
                       reason=data["reason"], raw=passed)
    return {**c, **revised, "reviewed": True}


def _check(result, data):
    return next((c for c in result["checks"] if c["checkId"] == data.get("checkId")
                 and c["at"] == data.get("at")), None)


@bp.post("/judgements/<jid>/reviews")
@scoped()
def review(department_id, jid):
    data = body()
    b, t, task, j, items, result = _locked(department_id, jid, data)
    c = _check(result, data)
    require(c, "判定检查项不存在", 404)
    require(c["verdict"] != "skipped", "未选用分支的检查无需复核")
    require(not open_proposal(department_id, jid), "已有纠正建议待二审", 409)
    op = data.get("action")
    require(op in ("uphold", "correct", "supplement", "rescore", "rate"), "复核操作无效")
    ids = data.get("evidenceIds")
    valid = {x["id"] for x in items if not x["expires_at"] or x["expires_at"] > now()}
    require(isinstance(ids, list) and all(isinstance(i, str) and i in valid for i in ids), "证据越界或已过期")
    detail = dict(trialId=t["id"], at=c["at"], checkId=c["checkId"], reason=text(data.get("reason"), "理由", 500),
                  evidenceIds=ids, evidenceHash=evidence_hash(items), original=c["verdict"])
    action_name = "review."+op
    if op in ("correct", "rate"):
        if op == "correct" and c["method"] == "rubric":
            require(c["passed"] is not None, "请先完成量表的首次人工判定")
        require(ids and set(c["evidenceIds"]) <= set(ids), "请核对同试验的原始证据")
        require(detail["evidenceHash"] == j["evidence_hash"], "证据已变化，请先重判", 409)
        suggestion = _correction(c, {**detail, "passed": data.get("passed"), "raw": data.get("raw")})
        c.update(suggestion)
        revised = aggregate(result["checks"], b["manifest"]["weights"])
        detail.update(suggested=suggestion, proposedScore=revised["score"])
        if op == "rate":
            require(c["method"] == "rubric" and detail["original"] == "pending", "仅可初次判定量表")
            detail["judgementId"] = save_score(b, t, revised, items, j)
        else:
            action_name = "review.propose"
            execute("UPDATE qd_eval_trial SET revision=revision+1,review_state='pending' WHERE id=?", t["id"])
    elif op == "rescore":
        require(j["verdict"] != "blocked", "已确认红线不得解除")
        detail["judgementId"] = rescore(b, t, task)
    elif op == "supplement":
        detail.update(assignee=text(data.get("assignee"), "补证责任人"),
                      missing=text(data.get("missing"), "待补证内容", 500))
        execute("UPDATE qd_eval_trial SET revision=revision+1,review_state='pending' WHERE id=?", t["id"])
    else:
        require(ids and c["passed"] is not None and detail["evidenceHash"] == j["evidence_hash"],
                "缺证或证据变化时需补证或重判")
        c["reviewed"] = True
        detail["judgementId"] = save_score(b, t, result, items, j)
    rid = action(department_id, action_name, "judgement", jid, detail, b["agent_id"])
    return dict(id=rid, **detail)


@bp.post("/reviews/<review_id>/decision")
@scoped()
def decision(department_id, review_id):
    data = body()
    proposal = one("""SELECT * FROM qd_eval_action WHERE department_id=? AND id=? AND action='review.propose'""",
                   department_id, review_id)
    require(proposal, "提案不存在", 404)
    require(proposal["actor_id"] != g.user["id"], "改判建议必须由另一位成员复审", 403)
    jid = proposal["target_id"]
    b, t, _, j, items, result = _locked(department_id, jid, data)
    change = json.loads(proposal["detail_json"])
    require((open_proposal(department_id, jid) or {}).get("id") == review_id, "提案已变化，请重新核对", 409)
    detail = dict(reason=text(data.get("reason"), "复审意见", 500))
    require(type(data.get("approve")) is bool, "请明确是否通过")
    if data["approve"]:
        require(change["evidenceHash"] == evidence_hash(items), "证据已变化，请驳回提案后重判", 409)
        require(all(not x["expires_at"] or x["expires_at"] > now() for x in items), "证据已过期", 409)
        _check(result, change).update(change["suggested"])
        revised = aggregate(result["checks"], b["manifest"]["weights"])
        detail["judgementId"] = save_score(b, t, revised, items, j)
    else:
        pending = any(x["passed"] is None or (x["required"] and not x["passed"])
                      for x in result["checks"] if not x.get("reviewed") and x["verdict"] != "skipped")
        execute("UPDATE qd_eval_trial SET revision=revision+1,review_state=? WHERE id=?",
                "pending" if pending or evidence_hash(items) != j["evidence_hash"] else "none", t["id"])
    op = "review.approve" if data["approve"] else "review.reject"
    return dict(id=action(department_id, op, "judgement", jid, detail, b["agent_id"], review_id), **detail)


@bp.post("/releases")
@scoped()
def release(department_id):
    data = body()
    b = batch(department_id, data.get("batchId"), True)
    unlocked(b)
    live(department_id, b)
    r = report(b, True)
    require(r["reportHash"] == data.get("reportHash"), "报告已有变化，请刷新", 409)
    require(not r["blockers"], "、".join(r["blockers"]))
    require(not _open_issues(department_id, b["agent_id"]), "仍有未关闭问题")
    baseline = {task["scenarioRevisionId"] for task in b["manifest"]["tasks"].values()}
    require(all(s["id"] in baseline for s in rows("""SELECT id FROM qd_eval_revision
                WHERE kind='scenario' AND stage='published' AND agent_id=?""", b["agent_id"])),
            "场景范围已变化，请重新执行")
    require(not one("""SELECT e.id FROM qd_eval_evidence e JOIN qd_eval_trial t ON t.id=e.trial_id
                       WHERE t.batch_id=? AND e.expires_at<=?""", b["id"], now()), "证据已过期，不能签认")
    snapshots = [dict(trialId=t["id"], judgementId=t["judgementId"],
                      evidenceHash=evidence_hash(evidence(t["id"]))) for t in r["trials"]]
    detail = dict(reason=text(data.get("reason"), "签认意见", 500), reportHash=r["reportHash"],
                  manifestHash=b["manifest_hash"], trials=snapshots)
    return dict(id=action(department_id, "release", "batch", b["id"], detail, b["agent_id"]), signed=True)


def _issue_list(department_id, aid):
    records = rows("""SELECT * FROM qd_eval_action WHERE department_id=? AND agent_id=?
                      AND action IN ('issue.create','issue.event') ORDER BY created_at DESC,id DESC""", department_id, aid)
    events = {}
    for x in records:
        if x["parent_id"]:
            events.setdefault(x["parent_id"], []).append(_event(x))
    for issue in records:
        if issue["action"] == "issue.create":
            history = sorted(events.get(issue["id"], []), key=lambda e: e["detail"]["sequence"])
            entry = _event(issue)
            yield {**entry, **entry["detail"], "history": history,
                   "state": history[-1]["state"] if history else "open"}


def _open_issues(department_id, aid):
    return any(i["state"] != "closed" for i in _issue_list(department_id, aid))


@query_route(bp, "/issues", EVAL_PAGE)
@scoped()
def issues(department_id):
    return listing(list(_issue_list(department_id, g.eval_agent_id)))


@bp.post("/issues")
@scoped()
def create_issue(department_id):
    data = body()
    b, t, task = get_trial(department_id, data.get("trialId"), True)
    j = current_judgement(t["id"])
    require(j and j["id"] == data.get("judgementId") and _check(json.loads(j["result_json"]), data),
            "检查项不存在或判定已更新", 409)
    detail = dict(title=text(data.get("title"), "问题标题"), owner=text(data.get("owner"), "负责人"),
                  reason=text(data.get("reason"), "问题原因", 500), caseId=task["caseId"], trialId=t["id"],
                  batchId=b["id"], versionNo=b["manifest"]["versionNo"], checkId=data["checkId"], at=data["at"])
    return dict(id=action(department_id, "issue.create", "judgement", j["id"], detail, b["agent_id"], state="open"))


@bp.post("/issues/<issue_id>/events")
@scoped()
def update_issue(department_id, issue_id):
    data = body()
    item = one("SELECT * FROM qd_eval_action WHERE action='issue.create' AND id=? AND department_id=?",
               issue_id, department_id)
    require(item and item["id"] == issue_id, "问题不存在", 404)
    check_selected_agent(item["agent_id"])
    history = _events(department_id, issue_id, "issue")
    require(data.get("revision") == len(history), "问题已被更新", 409)
    state = data.get("state")
    require(state in ("open", "fixed", "closed"), "未知问题状态")
    detail = dict(reason=text(data.get("reason"), "处理说明", 500), sequence=len(history)+1)
    if state in ("fixed", "closed"):
        detail.update(fixVersion=text(data.get("fixVersion"), "修复版本", 64))
    if state == "closed":
        b, t, task = get_trial(department_id, data.get("trialId"))
        original = json.loads(item["detail_json"])
        require(b["id"] != original["batchId"] and b["agent_id"] == item["agent_id"] and b["mode"] == "online"
                and b["manifest"]["versionNo"] == detail["fixVersion"] and task["caseId"] == original["caseId"]
                and b["created_at"] >= item["created_at"] and t["review_state"] != "pending"
                and detail["fixVersion"] != original["versionNo"] and b["state"] == "completed"
                and t["required"] and t["trial_no"] == 1 and (current_judgement(t["id"]) or {}).get("verdict") == "pass",
                "关闭问题需要修复版本新批次的同用例在线首跑通过")
        detail["trialId"] = t["id"]
    return dict(id=action(department_id, "issue.event", "issue", issue_id, detail, item["agent_id"], issue_id, state))


@query_route(bp, "/operations/<operation_id>", EVAL_SCOPE)
@scoped()
def operation(department_id, operation_id):
    item = one("""SELECT * FROM qd_eval_action WHERE id=? AND department_id=? AND action IN
                  ('start','cancel','rerun','rescore','export','release')""", operation_id, department_id)
    require(item and item["id"] == operation_id, "操作不存在", 404)
    check_selected_agent(item["agent_id"])
    state = batch(department_id, item["target_id"])["state"] if item["action"] == "start" else item["state"]
    return dict(id=operation_id, targetId=item["target_id"], state=state)


@query_route(bp, "/comparisons", f"{EVAL_SCOPE} baselineId candidateId")
@scoped()
def compare(department_id):
    base, target = (batch(department_id, query_params.get(x)) for x in ("baselineId", "candidateId"))
    require(base["agent_id"] == target["agent_id"] and base["id"] != target["id"], "请选择同智能体的不同批次")
    old, new = report(base), report(target)
    reasons = []
    for key, label in [("mode","执行方式"), ("environmentRevisionId","采集环境"),
                       ("schemeRevisionId","评测方案"), ("repeats","重复次数")]:
        if base["manifest"][key] != target["manifest"][key]:
            reasons.append(label+"不同")
    def signature(batch):
        return sorted(digest([task[k] for k in ["caseRevisionId", "identityRevisionId", "aclRevisionId",
                                                "fixtureRevisionId", "scenarioRevisionId"]])
                      for task in batch["manifest"]["tasks"].values())
    if signature(base) != signature(target):
        reasons.append("用例、身份、授权、场景或数据快照不同")
    if base["state"] != "completed" or target["state"] != "completed" or None in (old["score"], new["score"]):
        reasons.append("批次未完成或证据不完整")
    return dict(baseline=old, candidate=new, comparable=not reasons, reasons=reasons,
                delta=None if reasons else new["score"] - old["score"])


@bp.post("/exports")
@scoped()
def export_report(department_id):
    b = batch(department_id, body().get("batchId"))
    report_data = report(b, True)
    fmt = body().get("format", "json")
    require(fmt in ("csv", "json"), "仅支持 CSV 或 JSON")
    if fmt == "csv":
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(["批次", "版本号", "版本来源", "用例", "试验", "得分", "判定"])
        for t in report_data["trials"]:
            cells = [b["id"], report_data["versionNo"] or "未知", report_data["versionSource"],
                     t["caseId"], t["trialNo"], t["score"], t["verdict"]]
            writer.writerow(["'"+c if isinstance(c, str) and c.lstrip().startswith(("+","-","=","@")) else c
                             for c in cells])
        content = out.getvalue()
    else:
        content = encode(report_data)
    key = action(department_id, "export", "batch", b["id"], dict(format=fmt), b["agent_id"])
    return dict(id=key, content=content, format=fmt)

