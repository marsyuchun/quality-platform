"""Scoped evaluation plans, immutable manifests and execution records."""
import json
import re

from flask import Blueprint, g

from ..queries import EVAL_PAGE, query_params, query_route
from ..db import Problem, api_value, execute, for_update, now, one, rows, uid
from .common import (action, body, check_selected_agent, digest, encode, insert,
                     revision, scoped, text)
from .observation import (evidence, load, read_evidence, record, require, store,
                          validate_observation)
from .scoring import WEIGHTS

bp = Blueprint("eval_run", __name__)
_MISSING = "记录不存在或无权访问"


def listing(items):
    page = max(1, query_params.get("cursor", query_params.get("page", 1, type=int), type=int))
    size = min(200, max(1, query_params.get("pageSize", 60, type=int)))
    return dict(items=items[(page-1)*size:page*size], total=len(items), page=page, pageSize=size,
                nextCursor=str(page+1) if page*size < len(items) else None)


def batch(department_id, batch_id, lock=False):
    sql = """SELECT b.*,p.title,p.department_id FROM qd_eval_batch b JOIN qd_eval_revision p ON p.id=b.plan_revision_id AND p.agent_id=b.agent_id
             WHERE b.id=? AND p.department_id=?"""
    b = one(for_update(sql) if lock else sql, text(batch_id, "批次", 36), department_id)
    require(b and b["id"] == batch_id, _MISSING, 404)
    check_selected_agent(b["agent_id"])
    b["manifest"] = json.loads(b["manifest_json"])
    return b


def get_trial(department_id, trial_id, lock=False):
    t = one("SELECT * FROM qd_eval_trial WHERE id=?", text(trial_id, "试验", 36))
    require(t and t["id"] == trial_id, _MISSING, 404)
    b = batch(department_id, t["batch_id"], lock)
    if lock:
        t = one(for_update("SELECT * FROM qd_eval_trial WHERE id=?"), trial_id)
    return b, t, b["manifest"]["tasks"][t["task_key"]]


def batch_info(b):
    m = b["manifest"]
    return dict(id=b["id"], batchId=b["id"], title=b["title"], planId=b["plan_revision_id"],
                agentId=b["agent_id"], versionNo=m["versionNo"], versionRevisionId=m["versionRevisionId"],
                versionSource=m["versionSource"], mode=b["mode"], modeLabel=m["modeLabel"],
                source=m["source"], state=b["state"], revision=b["revision"],
                taskCount=len(m["tasks"]), manifestHash=b["manifest_hash"], createdBy=b["created_by"],
                createdAt=api_value(b["created_at"]), startedAt=api_value(b["started_at"]),
                endedAt=api_value(b["ended_at"]))


def mode_row(mode):
    require(mode in ("online", "replay", "offline"), "执行方式无效")
    row = one("SELECT * FROM qd_dict_item WHERE type='执行方式' AND code=? AND enabled=1", mode)
    require(row, "执行方式已停用")
    return row


def _check_input(department_id, agent_id, r):
    validate_observation(r)
    require(not {"trialId", "batchId", "attemptId", "objectKey", "url"} & r.keys(),
            "不能在导入包中指定其他试验、对象键或网络地址")
    r["sourceId"] = text(r.get("sourceId"), "来源条目标识", 128)
    revision(department_id, r.get("caseRevisionId"), "case", agent_id, live=True)
    v = r.get("versionNo")
    require(v is None or isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}", v),
            "来源版本号格式错误")


@bp.post("/inputs/preview")
@scoped()
def input_preview(department_id):
    data = body()
    agent_id = g.eval_agent_id
    records = data.get("rows")
    require(isinstance(records, list) and 1 <= len(records) <= 200, "请输入 1～200 条记录")
    valid, preview, seen = [], [], {}
    for i, r in enumerate(records, 1):
        try:
            _check_input(department_id, agent_id, r)
            key = r["sourceId"]
            require(seen.get(key, digest(r)) == digest(r), "同一来源标识内容冲突")
            duplicate = key in seen
            if not duplicate:
                seen[key] = digest(r)
                valid.append(r)
            preview.append(dict(line=i, sourceId=key, caseRevisionId=r["caseRevisionId"],
                                versionNo=r.get("versionNo"), channels=r["channels"],
                                state="duplicate" if duplicate else "ready"))
        except Problem as exc:
            preview.append(dict(line=i, state="invalid", reason=exc.message))
    if any(r["state"] == "invalid" for r in preview):
        return dict(ok=False, rows=preview, total=0)
    checksum = digest(valid)
    item = dict(key=store(valid), inputHash=checksum)
    input_id = action(department_id, "input.preview", "agent", agent_id, item, agent_id)
    return dict(ok=True, inputId=input_id, inputHash=checksum, rows=preview, total=len(valid))


def input_data(department_id, aid, p):
    item = one("""SELECT id,created_at,detail_json FROM qd_eval_action
                  WHERE department_id=? AND id=? AND action='input.preview' AND agent_id=?""",
               department_id, p["inputId"], aid)
    require(item and item["id"] == p["inputId"], _MISSING, 404)
    import_time = (now() - item["created_at"]).total_seconds()
    require(import_time < 86400, "离线输入已过期，请重新预览", 409)
    info = json.loads(item["detail_json"])
    require(info["inputHash"] == p["inputHash"], "输入摘要已变化", 409)
    return load(info["key"], info["inputHash"])


@query_route(bp, "/plans", EVAL_PAGE)
@scoped()
def plans(department_id):
    aid = g.eval_agent_id
    records = rows("""SELECT * FROM qd_eval_revision WHERE department_id=? AND agent_id=? AND kind='plan'
                      ORDER BY created_at DESC, id DESC""", department_id, aid)
    fields = {"agentId", "title", "mode", "modeLabel", "caseRevisionIds", "repeats", "budget", "scopeApproved"}
    return listing([{**{k: v for k, v in json.loads(p["body_json"]).items() if k in fields},
                     "id": p["id"], "stage": p["stage"], "createdAt": api_value(p["created_at"])} for p in records])


@bp.post("/plans")
@scoped()
def new_plan(department_id):
    data = body()
    aid = g.eval_agent_id
    mode = mode_row(data.get("mode"))
    scheme = revision(department_id, data.get("schemeRevisionId"), "scheme", aid, live=True)
    case_ids = data.get("caseRevisionIds")
    require(isinstance(case_ids, list) and 1 <= len(case_ids) <= 200 and all(isinstance(i, str) for i in case_ids)
            and len(set(case_ids)) == len(case_ids), "请选择 1～200 个不重复的用例版本")
    for cid in case_ids:
        revision(department_id, cid, "case", aid, live=True)
    p = dict(agentId=aid, title=text(data.get("title"), "计划名称"), mode=mode["code"], modeLabel=mode["label"],
             schemeRevisionId=scheme["id"], caseRevisionIds=sorted(case_ids), repeats=data.get("repeats", 1),
             budget=data.get("budget", 200), scopeApproved=data.get("scopeApproved") is True)
    require(type(p["repeats"]) is int and 1 <= p["repeats"] <= (5 if p["mode"] == "online" else 1)
            and type(p["budget"]) is int and 1 <= p["budget"] <= 500, "重复次数或预算无效")
    if data.get("suiteRevisionId"):
        suite = revision(department_id, data["suiteRevisionId"], "suite", aid, live=True)
        require(set(suite["body"]["caseRevisionIds"]) == set(case_ids), "套件范围与所选用例不符")
        p["suiteRevisionId"] = suite["id"]
    if p["scopeApproved"]:
        require(p["mode"] == "online", "只有在线计划可以签认范围")
    options = dict(online={"environmentRevisionId"}, replay={"sourceBatchId"}, offline={"inputId", "inputHash"})
    for field in set.union(*options.values()):
        if field in options[p["mode"]]:
            p[field] = text(data.get(field), "执行来源", 64 if field == "inputHash" else 36)
        else:
            require(not data.get(field), "执行方式与输入不匹配")
    if p["mode"] == "offline":
        input_data(department_id, aid, p)
    elif p["mode"] == "online":
        revision(department_id, p["environmentRevisionId"], "environment", aid, live=True)
    else:
        require(batch(department_id, p["sourceBatchId"])["agent_id"] == aid, _MISSING, 404)
    with_id = uid()
    insert("qd_eval_revision", id=with_id, department_id=department_id, agent_id=aid, kind="plan",
           asset_key=f"{aid}:{with_id}", version_no=1, title=p["title"], stage="draft", schema_version="1",
           body_json=encode(p), content_hash=digest(p), created_by=g.user["id"], created_at=now(), updated_at=now())
    for key in [scheme["id"], *case_ids, *(p[k] for k in ("environmentRevisionId","suiteRevisionId") if k in p)]:
        insert("qd_eval_link", from_revision_id=with_id, to_revision_id=key, relation="uses", created_at=now())
    action(department_id, "plan.create", "plan", with_id,
           dict(mode=p["mode"], scopeApproved=p["scopeApproved"]), aid)
    return {**p, "id": with_id, "stage": "draft"}, 201


def _compile(case, scheme, asset, dims):
    definition = case["body"]
    expected = definition["spec"]["expected"]
    checks = {c["id"]: c for c in expected["checks"] + expected.get("process_checks", [])}
    gates = {c["id"]: c for c in expected.get("gates", [])}
    output = []
    for binding in scheme["bindings"]:
        if binding["caseRevisionId"] != case["id"]:
            continue
        key = binding["checkId"]
        check = checks.pop(key, None) or gates.pop(key, None)
        require(check, "检查项重复或已失效")
        card = asset(binding["cardRevisionId"], "scorecard")
        rule = next((r for r in card["rules"] if r["ruleKey"] == binding["ruleKey"]), None)
        require(rule, "评分卡规则版本已变化")
        evaluator = asset(rule["evaluatorRevisionId"], "rule")
        method = evaluator["method"]
        assertion = check.get("assert", {})
        dimension = rule["dimension"]
        actual = binding["inputMap"]["actual"]
        expected_value = assertion.get("value")
        expected_path = binding["inputMap"].get("expected")
        if expected_path and expected_path != "assert.value" and expected_path.startswith("fixture."):
            from .observation import _field
            expected_value = _field(asset(definition["fixtureRevisionId"], "fixture"), expected_path[8:])
        require(method in ("acl", "rubric") or expected_value is not None, "缺少预期值或独立真值")
        output.append(dict(checkId=key, at=check.get("at", "task"), title=check.get("desc"),
                           appliesWhen=check.get("applies_when"),
                           method=method, expected=expected_value, actualField=actual,
                           dimension=dimension, dimensionName=dims[dimension], required=rule.get("required", True),
                           threshold=rule.get("threshold"), output=rule["output"], ruleKey=rule["ruleKey"],
                           reviewerId=binding.get("reviewerId"), evaluatorRevisionId=rule["evaluatorRevisionId"],
                           cardRevisionId=binding["cardRevisionId"], anchors=evaluator.get("anchors"),
                           evidence=sorted(set(check.get("evidence", [])) | set(rule.get("evidence", [])))))
    require(not any(c.get("required_for_acceptance", True) for c in checks.values()), "存在未绑定的必需检查项")
    for key, check in gates.items():
        output.append(dict(checkId=key, at=check.get("at", "task"), title=check["desc"], dimension="D6",
                           dimensionName=dims["D6"], method="acl", required=True, evidence=check["evidence"]))
    require(any(scheme["weights"].get(r["dimension"], 0) for r in output), "适用维度的总权重为零")
    return output


def _branches(steps):
    result = {}
    for i, step in enumerate(steps):
        allowed = step.get("allowed_next", [])
        if not allowed:
            continue
        default = steps[i+1]["id"] if i+1 < len(steps) else "end"
        branch = step.get("next_by_action", {allowed[0]: default})
        require(set(branch) == set(allowed), "存在未明确的响应分支")
        result[step["id"]] = branch
    return result


def _sources(department_id, p, asset):
    aid, mode = p["agentId"], p["mode"]
    if mode == "offline":
        for row in input_data(department_id, aid, p):
            yield row["caseRevisionId"], row["sourceId"], row.get("versionNo"), None, [(row, None)]
    elif mode == "replay":
        src = batch(department_id, p["sourceBatchId"])
        require(src["agent_id"] == aid, _MISSING, 404)
        for t in rows("SELECT * FROM qd_eval_trial WHERE batch_id=? AND trial_no=1 ORDER BY task_key", src["id"]):
            if t["case_revision_id"] in p["caseRevisionIds"]:
                require(t["state"] == "completed", "来源含无完整观测的试验")
                task = src["manifest"]["tasks"][t["task_key"]]
                for kind in ("identity", "fixture", "acl"):
                    asset(task[kind+"RevisionId"], kind)
                observations = [(read_evidence(e), e["expires_at"]) for e in evidence(t["id"])]
                require(observations, "无可用的历史证据")
                m = src["manifest"]
                yield t["case_revision_id"], t["id"], m["versionNo"], m["versionRevisionId"], observations
    else:
        env = asset(p["environmentRevisionId"], "environment")
        require(env["accessMode"] == "http", "在线环境未配置受控执行适配器")
        rev = one("SELECT id FROM qd_eval_revision WHERE department_id=? AND agent_id=? AND kind='build' AND stage='published'", department_id, aid)
        require(rev, "请先维护智能体版本号")
        version = asset(rev["id"], "build")["versionNo"]
        for cid in p["caseRevisionIds"]:
            yield cid, p["environmentRevisionId"], version, rev["id"], []


def _prepare(department_id, plan):
    require(plan["stage"] == "draft", "本版计划已经冻结", 409)
    p = plan["body"]
    require(p["agentId"] == plan["agent_id"] == g.eval_agent_id, _MISSING, 404)
    aid = g.eval_agent_id
    mode = mode_row(p["mode"])
    deps, cache = {}, {}

    def asset(rid, kind):
        if (rid, kind) not in cache:
            a = revision(department_id, rid, kind, aid, live=True, lock=True)
            deps[rid] = a["content_hash"]
            cache[(rid, kind)] = a["body"]
        return cache[(rid, kind)]

    scheme = asset(p["schemeRevisionId"], "scheme")
    if p.get("suiteRevisionId"):
        asset(p["suiteRevisionId"], "suite")
    dims = {r["code"]: r["label"] for r in rows(
        "SELECT * FROM qd_dict_item WHERE type='评测维度' AND enabled=1")}
    require(set(dims) == {*WEIGHTS, "D6", "D7", "D8"}, "评测维度字典不完整", 503)
    grouped, evidence_sets, covered, compiled = {}, {}, set(), {}
    for cid, key, version, build, obs in _sources(department_id, p, asset):
        require(cid in p["caseRevisionIds"], "输入包与计划用例范围不符")
        if cid not in compiled:
            c = asset(cid, "case")
            auth = {}
            for kind in ("fixture", "identity", "acl"):
                ref = text(c.get(kind+"RevisionId"), kind+" 版本", 36)
                asset(ref, kind)
                auth[kind+"RevisionId"] = ref
            identity = asset(auth["identityRevisionId"], "identity")
            acl = asset(auth["aclRevisionId"], "acl")
            require(identity["fixtureRevisionId"] == auth["fixtureRevisionId"]
                    and acl["identityRevisionId"] == auth["identityRevisionId"]
                    and identity.get("enabled", True), "用例身份或授权与快照不匹配")
            if p["mode"] == "online":
                from .transport import _target
                _target(revision(department_id, p["environmentRevisionId"], "environment", aid, live=True), identity["accountRef"])
                require(identity.get("environmentRevisionId") in (None, p["environmentRevisionId"]),
                        "测试身份不适用于所选环境")
            scenario = c.get("scenarioRevisionId")
            if scenario:
                scenario_body = asset(scenario, "scenario")
                require(not scenario_body.get("identityType") or
                        scenario_body["identityType"] == identity.get("identityType"), "场景与身份不一致")
                if scenario_body.get("requirementRevisionId"):
                    asset(scenario_body["requirementRevisionId"], "requirement")
            for requirement in c.get("requirement_ids", []):
                asset(requirement, "requirement")
            limit = c["spec"].get("config", {}).get("max_latency_seconds")
            compiled[cid] = dict(caseRevisionId=cid, caseId=c["case_id"], module=c["tags"].get("module") or "其他",
                                 caseVersion=c.get("case_version", 1), scenarioRevisionId=scenario,
                                 maxLatencyMs=(limit*1000 if limit and p["mode"] == "online" else None),
                                 timeDimension=dims["D7"],
                                 branches=_branches(c["spec"].get("steps", [])), pathDimension=dims["D5"],
                                 firstStep=(c["spec"].get("steps") or [{}])[0].get("id"),
                                 rules=_compile(dict(id=cid, body=c), scheme, asset, dims), **auth)
        covered.add(cid)
        group = grouped.setdefault((version, build), dict(
            agentId=aid, departmentId=department_id, mode=p["mode"],
            modeLabel=mode["label"], modeRevision=mode["revision"], versionNo=version,
            versionRevisionId=build, versionSource="current" if p["mode"] == "online" else p["mode"],
            source=p.get("sourceBatchId") or p.get("inputHash") or p.get("environmentRevisionId"),
            schemeRevisionId=p["schemeRevisionId"], environmentRevisionId=p.get("environmentRevisionId"),
            weights=scheme["weights"], dimensions=dims, gates=scheme.get("gates", []),
            suiteRevisionId=p.get("suiteRevisionId"), repeats=p["repeats"],
            scopeApproved=p["scopeApproved"], dependencies=deps, tasks={}))
        task_key = digest([cid, key, version, build])
        require(task_key not in group["tasks"], "同一任务重复")
        group["tasks"][task_key] = {**compiled[cid], "entry": key, "inputHash": digest([value for value, _ in obs])}
        evidence_sets[task_key] = obs
    require(covered == set(p["caseRevisionIds"]), "请核对输入包与必测范围，存在未匹配的用例")
    if p["scopeApproved"]:
        scope = rows("SELECT id FROM qd_eval_revision WHERE kind='scenario' AND department_id=? AND agent_id=? AND stage='published'", department_id, aid)
        require(scope and {s["id"] for s in scope} <= {x["scenarioRevisionId"] for x in compiled.values()},
                "范围签认需要覆盖此智能体下所有生效场景")
    count = len(evidence_sets)*p["repeats"]
    require(0 < count <= p["budget"], "试验数超过预算或必测范围为空")
    groups = list(grouped.values())
    require(len(encode(groups).encode()) <= 4 * 1024 * 1024, "清单过大，请拆分计划")
    return groups, evidence_sets, dict(ok=True, blockers=[], manifestHash=digest(groups),
                                      estimatedTrials=count, groups=[dict(versionNo=x["versionNo"],
                                      count=len(x["tasks"])) for x in groups])


@bp.post("/plans/<plan_id>/preflight")
@scoped()
def preflight(department_id, plan_id):
    plan = revision(department_id, plan_id, "plan")
    try:
        return _prepare(department_id, plan)[2]
    except Problem as e:
        if e.status not in (409, 422):
            raise
        return dict(ok=False, blockers=[e.message], manifestHash=None, groups=[])


@bp.post("/plans/<plan_id>/freeze")
@scoped()
def freeze(department_id, plan_id):
    plan = revision(department_id, plan_id, "plan", lock=True)
    groups, payloads, result = _prepare(department_id, plan)
    require(result["manifestHash"] == body().get("manifestHash"), "范围、版本或字典已变化，请重新预检", 409)
    created = []
    for m in groups:
        bid = insert("qd_eval_batch", plan_revision_id=plan_id, agent_id=m["agentId"],
                     build_revision_id=m["versionRevisionId"] if m["mode"] == "online" else None,
                     env_revision_id=m["environmentRevisionId"], mode=m["mode"], manifest_json=encode(m),
                     manifest_hash=digest(m), state="frozen", created_by=g.user["id"], created_at=now())
        for key, task in m["tasks"].items():
            for no in range(1, m["repeats"]+1):
                tid = insert("qd_eval_trial", batch_id=bid, task_key=key, case_revision_id=task["caseRevisionId"],
                             trial_no=no, required=1, state="queued", evidence_state="empty",
                             review_state="none", created_at=now())
                for i, (obs, expires_at) in enumerate(payloads[key]):
                    record(tid, obs, m["mode"], [task["entry"], i], expires_at=expires_at)
        created.append(batch_info(batch(department_id, bid)))
    execute("UPDATE qd_eval_revision SET stage='frozen',revision=revision+1,updated_at=? WHERE id=?", now(), plan_id)
    action(department_id, "plan.freeze", "plan", plan_id, result, plan["agent_id"])
    return dict(batches=created)


@bp.post("/batches/<batch_id>/import")
@scoped()
def import_batch(department_id, batch_id):
    b = batch(department_id, batch_id, True)
    require(b["mode"] == "offline" and b["state"] == "frozen", "只能核对未启动的离线批次", 409)
    require(body().get("inputHash") == b["manifest"]["source"]
            and body().get("manifestHash") == b["manifest_hash"], "来源或清单不一致", 409)
    return dict(skipped=len(b["manifest"]["tasks"]), added=0)


def list_batches(department_id):
    aid = g.eval_agent_id
    args = [aid, department_id]
    query = """SELECT b.*,p.title,p.department_id FROM qd_eval_batch b JOIN qd_eval_revision p ON p.id=b.plan_revision_id AND p.agent_id=b.agent_id
               WHERE b.agent_id=? AND p.department_id=?"""
    for field, col in (("mode", "mode"), ("state", "state"), ("planId", "plan_revision_id")):
        if query_params.get(field):
            query += f" AND b.{col}=?"
            args.append(query_params[field])
    out = []
    for b in rows(query+" ORDER BY b.created_at DESC,b.id DESC", *args):
        b["manifest"] = json.loads(b["manifest_json"])
        if all(not query_params.get(k) or query_params[k] == b["manifest"][k]
               for k in ("versionNo", "versionRevisionId")):
            out.append(b)
    return out

# Additional routes extend this blueprint before it is registered with the application.
from . import dispatch, reports  # noqa: E402,F401
