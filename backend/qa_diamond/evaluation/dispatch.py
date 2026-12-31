"""Short lease transactions. Never hold a request or DB connection while awaiting an agent."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import json
from threading import BoundedSemaphore
import time

from flask import after_this_request, current_app, g

from ..automation_shared import authenticated_write, require_department
from ..queries import EVAL_SCOPE, query_route
from ..db import close_connection, execute, for_update, now, one, rows, transaction, uid
from .common import (action, agent, body, digest, encode, insert,
                     revision, scoped, text)
from .execution import batch, bp, get_trial, mode_row
from .observation import (evidence, evidence_hash, judge, read_evidence, record, require,
                          responses_at, validate_observation)
from .transport import invoke

_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="eval")
_capacity = BoundedSemaphore(16)


def signed(b):
    return one("SELECT id FROM qd_eval_action WHERE action='release' AND target_id=?", b["id"])


def unlocked(b):
    require(not signed(b), "已签认报告禁止覆盖，请另行验收", 409)


def live(department_id, b):
    m = b["manifest"]
    require(department_id == m["departmentId"] and b["agent_id"] == m["agentId"], "部门变化，请重新核验", 409)
    mode_row(b["mode"])
    agent(department_id, b["agent_id"], lock=True)
    # A retired upstream revision (including a newer build with the same number) invalidates dispatch.
    dependencies = m["dependencies"]
    args = list(dependencies)
    sql = """SELECT id,content_hash FROM qd_eval_revision WHERE department_id=? AND stage='published'
             AND (agent_id=? OR (agent_id IS NULL AND kind IN ('rule','scorecard')))
             AND (valid_until IS NULL OR valid_until>?) AND id IN (""" + ",".join("?" for _ in args) + ")"
    active = {v["id"]: v["content_hash"] for v in rows(sql, department_id, b["agent_id"], now(), *args)}
    require(active == dependencies, "依赖版本、授权或有效期已变化，请重建计划", 409)


def current_judgement(tid):
    return one("SELECT * FROM qd_eval_judgement WHERE trial_id=? ORDER BY judgement_no DESC LIMIT 1", tid)


def save_score(b, t, result, items, previous=None):
    tid = t["id"]
    jid = insert("qd_eval_judgement", trial_id=tid,
                 judgement_no=previous["judgement_no"]+1 if previous else 1,
                 previous_id=previous["id"] if previous else None, scheme_revision_id=b["manifest"]["schemeRevisionId"],
                 evidence_hash=evidence_hash(items), result_json=encode(result), score=result["score"],
                 verdict=result["verdict"], created_by=g.user["id"], created_at=now())
    review = "pending" if any(c["passed"] is None or c["required"] and not c["passed"]
                              for c in result["checks"] if not c.get("reviewed") and c["verdict"] != "skipped") else "none"
    execute("""UPDATE qd_eval_trial SET state='completed',ended_at=COALESCE(ended_at,?),revision=revision+1,
               evidence_state=?,review_state=?,lease_until=NULL,lease_owner=NULL WHERE id=?""",
            now(), "complete" if result["complete"] else "partial", review, tid)
    return jid


def verify_sources(b, task):
    for kind in ("acl", "identity", "fixture"):
        revision(b["department_id"], task[kind+"RevisionId"], kind, b["agent_id"], live=True)


def rescore(b, t, task):
    verify_sources(b, task)
    previous = current_judgement(t["id"])
    items = evidence(t["id"])
    data = [(x["id"], read_evidence(x)) for x in items]
    elapsed = None
    if b["mode"] == "online":
        attempts = rows("SELECT id,mapping_json FROM qd_eval_attempt WHERE trial_id=?", t["id"])
        times = []
        for attempt in attempts:
            ms = json.loads(attempt["mapping_json"]).get("elapsedMs")
            if ms is None:
                extra = {obs["elapsedMs"] for row, (_, obs) in zip(items, data)
                         if row["origin"] == "supplement" and row["attempt_id"] == attempt["id"]
                         and type(obs.get("elapsedMs")) is int and 0 <= obs["elapsedMs"] <= 900000}
                ms = extra.pop() if len(extra) == 1 else None
            times.append(ms)
        if times and all(ms is not None for ms in times):
            elapsed = sum(times)
        execute("UPDATE qd_eval_trial SET elapsed_ms=? WHERE id=?", elapsed, t["id"])
    result = judge(task, b["manifest"]["weights"], data, elapsed)
    return save_score(b, t, result, items, previous)


def _candidates(observation):
    options = []
    for entry in observation.get("interrupts", []):
        message = entry.get("message") if isinstance(entry, dict) else None
        if not isinstance(message, dict):
            continue
        values = message.get("options") or message.get("candidates")
        if not isinstance(values, list):
            continue
        for value in values:
            key = value.get("id") if isinstance(value, dict) else value
            if isinstance(key, str) and 0 < len(key) <= 80:
                options.append(key)
    return options


def _refresh(b):
    states = {x["state"] for x in rows("SELECT DISTINCT state FROM qd_eval_trial WHERE batch_id=?", b["id"])}
    if b["state"] != "running" or states & {"queued", "running"}:
        return
    state = "waiting" if "waiting" in states else "error" if "error" in states else "completed"
    execute("UPDATE qd_eval_batch SET state=?,revision=revision+1,ended_at=? WHERE id=?",
            state, None if state == "waiting" else now(), b["id"])


def _next_step(task, steps, obs):
    current = obs["at"]
    if task.get("branches"):
        actions = responses_at(obs, current)
        # End dispatch on missing or illegal actions. The scorer records why the path stopped.
        return task["branches"][current].get(actions.pop(), "end") if len(actions) == 1 else "end"
    index = next(i for i, step in enumerate(steps) if step["id"] == current)
    return steps[index + 1]["id"] if index + 1 < len(steps) else "end"


def _destination(steps, attempt):
    key = json.loads(attempt["mapping_json"]).get("nextStep")
    require(key, "缺少已核实的分支路径，停止派发")
    if key == "end":
        return None
    return next(step for step in steps if step["id"] == key)


def _next(department_id, bid, owner):
    with authenticated_write():
        require_department(department_id)
        agent(department_id, g.eval_agent_id, lock=True)
        b = batch(department_id, bid, True)
        if b["state"] != "running":
            return
        t = one(for_update("""SELECT * FROM qd_eval_trial WHERE batch_id=? AND state='queued'
                             ORDER BY trial_no,id LIMIT 1"""), bid)
        if not t:
            _refresh(b)
            return
        live(department_id, b)
        execute("""UPDATE qd_eval_trial SET state='running',lease_until=?,lease_owner=?,started_at=COALESCE(started_at,?),
                   revision=revision+1 WHERE id=?""", now()+timedelta(minutes=5), owner, now(), t["id"])
        return t["id"]


def _process(department_id, tid, owner):
    while True:
        with authenticated_write():
            require_department(department_id)
            agent(department_id, g.eval_agent_id, lock=True)
            b, t, task = get_trial(department_id, tid, True)
            if b["state"] != "running" or t["lease_owner"] != owner:
                return
            live(department_id, b)
            if b["mode"] != "online":
                rescore(b, t, task)
                return
            aid = b["agent_id"]
            case = revision(department_id, t["case_revision_id"], "case", aid, live=True)["body"]
            spec = case["spec"]
            steps = spec.get("steps") or [dict(id="task", action="ask", text=spec.get("task"))]
            history = rows("SELECT * FROM qd_eval_attempt WHERE trial_id=? ORDER BY attempt_no", tid)
            last = history[-1] if history else None
            step = _destination(steps, last) if last else steps[0]
            if step is None:
                rescore(b, t, task)
                return
            require(len(history) < len(steps), "试验步骤异常")
            conversation = last["conversation_id"] if last else None
            if last:
                require(conversation and last["state"] == "completed", "缺少可续接的会话，禁止猜测重发")
            require(step["action"] in ("ask", "followup", "reply", "send"),
                    "未观察到当前会话的选择中断，停止派发")
            prompt = step["text"]
            require(isinstance(prompt, str) and prompt.strip(), "用户输入不完整")
            env = revision(department_id, b["env_revision_id"], "environment", aid, live=True)
            account = revision(department_id, task["identityRevisionId"], "identity", aid, live=True)["body"]["accountRef"]
            attempt = insert("qd_eval_attempt", trial_id=tid, step_key=step["id"], attempt_no=len(history)+1,
                             dispatch_key=digest([tid, step["id"]]), state="sending", mapping_json="{}",
                             created_at=now(), sent_at=now())
            execute("UPDATE qd_eval_trial SET lease_until=? WHERE id=?", now()+timedelta(minutes=5), tid)
        close_connection(None)
        started = time.monotonic()
        obs = invoke(env, prompt, conversation, account)
        elapsed = int((time.monotonic()-started)*1000)
        # Record only the response to the already issued request. The next step
        # must recheck the user's session, grants and live dependencies.
        with transaction():
            get_trial(department_id, tid, True)
            obs["at"] = step["id"]
            require(not conversation or obs.get("conversationId", conversation) == conversation,
                    "返回会话与试验不符", 409)
            next_step = _next_step(task, steps, obs)
            waiting = (obs.get("outcome") == "interrupt" or bool(obs.get("interrupts"))) and next_step != "end"
            if waiting:
                # Platform-issued receipt, never an upstream resume token. It is only retrievable
                # through the restricted evidence endpoint and is never sent over a network.
                obs["handoff"] = uid()
            obs["channels"] = list(dict.fromkeys([*obs.get("channels", []), "snapshot"]))
            record(tid, obs, "online", attempt, attempt)
            failed = obs.get("outcome") in ("failure", "error")
            execute("""UPDATE qd_eval_attempt SET state=?,conversation_id=?,run_id=?,request_id=?,
                       resume_hash=?,ended_at=?,mapping_json=? WHERE id=?""", "error" if failed else "waiting" if waiting else "completed",
                    obs.get("conversationId", conversation), obs.get("runId"), obs.get("requestId"),
                    digest(obs["handoff"]) if waiting else None, now(),
                    encode({"nextStep": next_step, "elapsedMs": elapsed}), attempt)
            if failed:
                execute("""UPDATE qd_eval_trial SET state='error',ended_at=?,lease_until=NULL,lease_owner=NULL,
                           revision=revision+1 WHERE id=? AND lease_owner=?""", now(), tid, owner)
                return
            if waiting:
                execute("""UPDATE qd_eval_trial SET state='waiting',lease_until=NULL,lease_owner=NULL,
                           revision=revision+1 WHERE id=? AND lease_owner=?""", tid, owner)
                return


def _worker(app, user, department_id, bid, agent_id):
    with app.app_context():
        g.user = user
        g.eval_agent_id = agent_id
        owner = uid()
        while True:
            tid = None
            try:
                tid = _next(department_id, bid, owner)
                if not tid:
                    break
                _process(department_id, tid, owner)
            except Exception as exc:
                app.logger.warning("评测试验中止 %s %s", tid or bid, type(exc).__name__)
                # Never resend a request whose delivery may have succeeded.
                with transaction():
                    if tid:
                        execute("""UPDATE qd_eval_trial SET state='error',lease_until=NULL,lease_owner=NULL,
                                   revision=revision+1,ended_at=? WHERE id=? AND lease_owner=?""", now(), tid, owner)
                        execute("UPDATE qd_eval_attempt SET state='unknown' WHERE trial_id=? AND state='sending'", tid)
                    else:
                        execute("""UPDATE qd_eval_batch SET state='paused',revision=revision+1
                                   WHERE id=? AND state='running'""", bid)
                        break
            finally:
                close_connection(None)


def schedule(department_id, b):
    app, user = current_app._get_current_object(), dict(g.user)
    execute("UPDATE qd_eval_batch SET state='running',started_at=COALESCE(started_at,?),ended_at=NULL,"
            "revision=revision+1 WHERE id=?", now(), b["id"])
    require(_capacity.acquire(blocking=False), "评测队列已满，请稍后重试", 429)

    def dispatch():
        try:
            _worker(app, user, department_id, b["id"], b["agent_id"])
        finally:
            _capacity.release()

    @after_this_request
    def after_commit(response):
        if response.status_code >= 300:
            _capacity.release()
        elif app.testing:
            dispatch()
        else:
            _pool.submit(dispatch)
        return response


@bp.post("/batches/<batch_id>/<any(start,cancel):operation>")
@scoped()
def dispatch_batch(department_id, batch_id, operation):
    b = batch(department_id, batch_id, True)
    unlocked(b)
    require(body().get("manifestHash") == b["manifest_hash"], "清单摘要不匹配", 409)
    if operation == "cancel":
        require(b["state"] in ("frozen", "running", "waiting", "paused"), "当前状态不能取消", 409)
        reason = text(body().get("reason"), "取消原因", 500)
        execute("""UPDATE qd_eval_batch SET state='cancelled',revision=revision+1,ended_at=? WHERE id=?""",
                now(), batch_id)
        execute("""UPDATE qd_eval_trial SET state='cancelled',revision=revision+1,ended_at=?,
                   lease_owner=NULL,lease_until=NULL WHERE batch_id=? AND state IN ('queued','running','waiting')""",
                now(), batch_id)
        return dict(operationId=action(department_id, "cancel", "batch", batch_id, dict(reason=reason), b["agent_id"]),
                    state="cancelled")
    live(department_id, b)
    if b["state"] == "running":
        require(one("SELECT id FROM qd_eval_trial WHERE batch_id=? AND state='running' AND lease_until<=?",
                    batch_id, now()), "批次正在执行", 409)
        execute("""UPDATE qd_eval_trial SET state='error',lease_owner=NULL,lease_until=NULL,ended_at=?
                   WHERE batch_id=? AND state='running' AND lease_until<=?""", now(), batch_id, now())
    else:
        require(b["state"] in ("frozen", "paused"), "当前状态不能启动", 409)
    schedule(department_id, b)
    op_id = action(department_id, "start", "batch", batch_id, {}, b["agent_id"])
    return dict(operationId=op_id, batchId=batch_id, state="running"), 202


@bp.post("/trials/<trial_id>/<any(evidence,resume,rescore,rerun):operation>")
@scoped()
def trial_operation(department_id, trial_id, operation):
    b, t, task = get_trial(department_id, trial_id, True)
    aid, data = b["agent_id"], body()
    unlocked(b)
    require(type(data.get("revision")) is int and t["revision"] == data["revision"], "试验已变化", 409)
    reason = text(data.get("reason"), "处理理由", 500)
    if operation == "rerun":
        require(t["state"] == "completed"
                and b["state"] in ("completed", "error"), "仅已完成的试验可诊断复跑", 409)
        live(department_id, b)
        no = one("SELECT MAX(trial_no) n FROM qd_eval_trial WHERE batch_id=? AND task_key=?",
                 b["id"], t["task_key"])["n"]+1
        require(no <= 10, "单任务试验数已到上限", 429)
        new_id = insert("qd_eval_trial", batch_id=b["id"], task_key=t["task_key"],
                        case_revision_id=t["case_revision_id"], trial_no=no, required=0, parent_trial_id=trial_id,
                        state="queued", evidence_state="empty", review_state="none", created_at=now())
        if b["mode"] != "online":
            items = evidence(trial_id)
            require(items, "缺少可复跑的证据", 409)
            for item in items:
                record(new_id, read_evidence(item), b["mode"], item["id"], expires_at=item["expires_at"])
        schedule(department_id, b)
        action(department_id, operation, "trial", trial_id, dict(reason=reason, trialId=new_id), aid)
        return dict(trialId=new_id), 202
    if operation == "rescore":
        require(t["state"] == "completed", "该试验尚无已判记录", 409)
        from .reports import open_proposal
        prev = current_judgement(trial_id)
        require(not open_proposal(department_id, prev["id"]), "存在待复审的纠正建议", 409)
        require(data.get("evidenceHash") == evidence_hash(evidence(trial_id)), "证据已更新", 409)
        require(prev["verdict"] != "blocked", "已确认红线不得解除", 409)
        jid = rescore(b, t, task)
        action(department_id, operation, "trial", trial_id, dict(reason=reason, judgementId=jid), aid)
        return dict(judgementId=jid)
    item = data.get("observation")
    require(isinstance(item, dict) and item.get("trialId") == trial_id
            and digest(item) == data.get("contentHash"), "补充证据与试验或摘要不符")
    validate_observation(item)
    verify_sources(b, task)
    attempt_id = item.get("attemptId")
    if b["mode"] == "online":
        attempt = one("SELECT * FROM qd_eval_attempt WHERE trial_id=? AND id=?", trial_id, text(attempt_id, "尝试 ID", 36))
        require(attempt and attempt["id"] == attempt_id and
                (operation == "resume" or attempt["step_key"] == item.get("at"))
                and attempt["conversation_id"] == item.get("conversationId")
                and attempt["request_id"] == item.get("parentRequestId" if operation=="resume" else "requestId"),
                "证据不属于同一步请求")
    else:
        require(not attempt_id, "导入记录不可指定尝试")
    if operation == "resume":
        require(t["state"] == "waiting" and b["mode"] == "online" and b["state"] == "waiting",
                "当前试验无需续接", 409)
        live(department_id, b)
        require(attempt["resume_hash"] and attempt["resume_hash"] == digest(data.get("token"))
                and attempt["state"] == "waiting" and attempt["request_id"] and attempt["conversation_id"]
                and now()-attempt["ended_at"] < timedelta(minutes=15), "恢复凭据无效、已消费或过期", 409)
        parent = next(e for e in evidence(trial_id) if e["attempt_id"] == attempt_id and e["origin"] == "online")
        options = _candidates(read_evidence(parent))
        steps = revision(department_id, task["caseRevisionId"], "case", aid, live=True)["body"]["spec"].get("steps", [])
        step_no = attempt["attempt_no"]
        step = _destination(steps, attempt)
        require(step and step["id"] == item.get("at")
                and step["action"] in ("select", "click_followup", "ask_from_card")
                and step.get("source_step", attempt["step_key"]) == attempt["step_key"]
                and options.count(item.get("selectedId")) == 1 and "selection" in item["channels"]
                and item.get("outcome") == "success", "须提供同一步真实候选和已完成的选择记录")
        selector = step.get("selector")
        if selector:
            require(selector.get("field") == "id" and selector.get("value") == item["selectedId"],
                    "须按用例匹配有唯一 ID 的真实候选")
        elif step["action"] == "select":
            require(step["text"] == item["selectedId"], "选择的对象不符合用例预期")
        next_step = _next_step(task, steps, item)
        elapsed = item.get("elapsedMs")
        require(elapsed is None or type(elapsed) is int and 0 <= elapsed <= 900000,
                "续接耗时须为有效的服务耗时毫秒数")
        request_id = text(item.get("requestId"), "实际续接请求 ID", 128)
        require(request_id != attempt["request_id"], "需要独立的续接请求 ID")
        child = insert("qd_eval_attempt", trial_id=trial_id, step_key=item["at"], attempt_no=step_no+1,
                       dispatch_key=digest([trial_id,item["at"]]), state="completed",
                       conversation_id=attempt["conversation_id"], request_id=request_id,
                       parent_request_id=attempt["request_id"], mapping_json=encode(
                           {"origin": "runner", "nextStep": next_step, "elapsedMs": elapsed}),
                       created_at=now(), ended_at=now())
        record(trial_id, item, "runner", child, child)
        execute("UPDATE qd_eval_attempt SET state='completed' WHERE id=?", attempt_id)
        action(department_id, "resume", "trial", trial_id, dict(reason=reason, attemptId=child), aid)
        if next_step == "end":
            jid = rescore(b, t, task)
            _refresh({**b, "state":"running"})
            return dict(judgementId=jid)
        execute("UPDATE qd_eval_trial SET state='queued',revision=revision+1 WHERE id=?", trial_id)
        schedule(department_id,b)
        return dict(trialId=trial_id), 202
    require(t["state"] == "completed", "只可为已完成试验补证", 409)
    existing = next((e for e in evidence(trial_id) if e["content_hash"] == digest(item)), None)
    if existing:
        return dict(evidenceId=existing["id"], skipped=True)
    eid = record(trial_id, item, "supplement", [trial_id, digest(item)], attempt_id)
    execute("UPDATE qd_eval_trial SET review_state='pending',revision=revision+1 WHERE id=?", trial_id)
    action(department_id, operation, "trial", trial_id, dict(reason=reason, evidenceId=eid), aid)
    return dict(evidenceId=eid)


@query_route(bp, "/evidence/<evidence_id>", EVAL_SCOPE)
@scoped()
def evidence_detail(department_id, evidence_id):
    item = one("SELECT * FROM qd_eval_evidence WHERE id=?", evidence_id)
    require(item and item["id"] == evidence_id, "证据不存在", 404)
    b, _, task = get_trial(department_id, item["trial_id"])
    verify_sources(b, task)
    return dict(id=evidence_id, contentHash=item["content_hash"], data=read_evidence(item))


def recover_interrupted():
    """The portal runs one backend. On restart reclaim unissued work, isolate uncertain deliveries."""
    from ..db import transaction
    with transaction():
        for b in rows(for_update("SELECT id FROM qd_eval_batch WHERE state='running'")):
            for trial in rows("SELECT id FROM qd_eval_trial WHERE batch_id=? AND state='running'", b["id"]):
                key = trial["id"]
                pending = execute("""UPDATE qd_eval_attempt SET state='unknown'
                                     WHERE trial_id=? AND state='sending'""", key)
                execute("""UPDATE qd_eval_trial SET state=?,lease_owner=NULL,lease_until=NULL,
                           revision=revision+1,ended_at=? WHERE id=?""", "error" if pending else "queued",
                        now() if pending else None, key)
            execute("UPDATE qd_eval_batch SET state='paused',revision=revision+1 WHERE id=?", b["id"])

