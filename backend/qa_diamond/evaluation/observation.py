"""Encrypted, size-bounded evidence and channel-aware scoring."""
from datetime import timedelta
import json
import os
from pathlib import Path
import re

from flask import current_app

from ..db import Problem, now, rows, uid
from ..feishu import _decrypt, _encrypt
from .common import digest, encode, insert
from .scoring import aggregate, assess, pending


def require(condition, message, status=422):
    if not condition:
        raise Problem(status, message)


def _location(key):
    require(bool(re.fullmatch(r"[a-f0-9-]{36}", key)), "无效证据标识")
    root = Path(current_app.config["RUNTIME_DIR"]) / "evaluation"
    root.mkdir(mode=0o700, exist_ok=True, parents=True)
    return root / key


def store(payload):
    key, raw = uid(), encode(payload)
    require(len(raw.encode()) <= 4 * 1024 * 1024, "单份证据超过 4 MB")
    cipher = _encrypt(raw)
    try:
        with os.fdopen(os.open(_location(key), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            f.write(cipher)
    except OSError:
        raise Problem(503, "证据区写入失败") from None
    return key


def load(key, checksum):
    try:
        payload = json.loads(_decrypt(_location(key).read_text()))
    except (OSError, ValueError, Problem):
        raise Problem(409, "证据不可读，请核对保留期限和密钥") from None
    require(digest(payload) == checksum, "证据摘要不一致", 409)
    return payload


def validate_observation(data):
    require(isinstance(data, dict), "观测必须为对象")
    require(isinstance(data.get("channels"), list) and data["channels"] and
            all(isinstance(k, str) and 0 < len(k) <= 24 for k in data["channels"]), "请指定实际取证渠道")
    require(isinstance(data.get("observed", {}), dict) and isinstance(data.get("gates", {}), dict)
            and all(type(v) is bool for v in data.get("gates", {}).values()), "实测字段须为对象，门禁须为布尔值")
    require(not re.search(r'"(password|authorization|cookie|token|secret|access[_-]?token|private[_-]?key|api[_-]?key)"\s*:',
                          encode(data), re.I), "请先去除证据中的凭据")


def record(trial_id, data, origin, source, attempt_id=None, expires_at=None):
    validate_observation(data)
    checksum = digest(data)
    return insert("qd_eval_evidence", trial_id=trial_id, attempt_id=attempt_id, origin=origin,
                  channel="observation", source_key=digest(source), object_key=store(data),
                  content_hash=checksum, access_level="restricted",
                  metadata_json=encode(dict(channels=data["channels"], step=data.get("at"))),
                  captured_at=now(), created_at=now(), expires_at=expires_at or now()+timedelta(days=30))


def evidence(trial_id):
    return rows("SELECT * FROM qd_eval_evidence WHERE trial_id=? ORDER BY captured_at,id", trial_id)


def read_evidence(item):
    require(not item["expires_at"] or item["expires_at"] > now(), "证据已过期", 409)
    return load(item["object_key"], item["content_hash"])


def evidence_hash(items):
    return digest(sorted((x["id"], x["content_hash"]) for x in items))


def _field(obj, path):
    if not isinstance(obj, dict) or not isinstance(path, str):
        return None
    if path in obj:
        return obj[path]
    for name in path.split("."):
        if not isinstance(obj, dict):
            return None
        obj = obj.get(name)
    return obj


def _masked(value):
    if value is None or type(value) in (int, float, bool) and abs(value)<10**8:
        return value
    if isinstance(value, list):
        return f"共 {len(value)} 项"
    if isinstance(value, str) and re.fullmatch(r"[A-Z]{1,3}[0-9]{0,4}", value):
        return value
    return "已脱敏"


def responses_at(obs, step):
    if obs.get("at") not in (None, step):
        return set()
    observed = obs.get("observed", {})
    values = observed.get(step, {}) if obs.get("at") is None else observed
    action = values.get("action") if isinstance(values, dict) else None
    actions = {action} if isinstance(action, str) and action else set()
    if obs.get("at") == step:
        if isinstance(obs.get("action"), str) and obs["action"]:
            actions.add(obs["action"])
        if obs.get("interrupts"):
            actions.add("wait_selection")
    return actions


def _path(task, observations):
    """Traverse the frozen graph. Never select a branch from the score or answer text."""
    steps, branch = {}, task.get("branches")
    at = task.get("firstStep")
    if not branch:
        return steps, None
    while at != "end":
        require(at in branch and at not in steps, "冻结的分支定义无效")
        choices = set().union(*(responses_at(obs, at) for _, obs in observations))
        if len(choices) != 1:
            return steps, (at, pending("步骤响应缺失或证据矛盾"))
        action = choices.pop()
        if action not in branch[at]:
            return steps, (at, dict(passed=False, score=None, raw=False, verdict="fail",
                                    reason="实际响应不符合该步骤允许的动作"))
        steps[at] = action
        at = branch[at][action]
    return steps, None


def judge(task, weights, observations, elapsed=None):
    checks = []
    limit = task.get("maxLatencyMs")
    if limit is not None:
        key = "latency"
        while any(c["checkId"] == key for c in task["rules"]):
            key += "_"
        timely = None if elapsed is None else elapsed <= limit
        checks.append(dict(checkId=key, at="task", title="任务时限（毫秒）", method="latency", dimension="D7",
                           dimensionName=task["timeDimension"], required=True, expected=limit, actual=elapsed,
                           passed=timely, raw=elapsed, score=None,
                           verdict="pending" if timely is None else "pass" if timely else "fail",
                           reason="缺少实际请求耗时" if timely is None else "未超过用例时限" if timely else "实测超过用例时限",
                           missing=["实际耗时"] if elapsed is None else [], evidence=["请求耗时"],
                           evidenceIds=[eid for eid, _ in observations]))
    path, issue = _path(task, observations)
    if issue:
        step, outcome = issue
        key = "branch"
        while any(c["checkId"] == key for c in task["rules"]):
            key += "_"
        checks.append(dict(checkId=key, at=step, title="多轮响应路径", method="path", dimension="D5",
                           dimensionName=task["pathDimension"], required=True, expected=None, actual=None,
                           missing=[] if outcome["passed"] is False else ["响应动作"], evidence=["响应动作"],
                           evidenceIds=[eid for eid, _ in observations], **outcome))
    for rule in task["rules"]:
        at, key, method = rule["at"], rule["checkId"], rule["method"]
        when = rule.get("appliesWhen")
        if when and path.get(when["step"]) != when["action"]:
            uncertain = issue and when["step"] not in path
            outcome = pending("缺少判定适用条件的响应动作" if uncertain else "未选用此分支")
            if not uncertain:
                outcome["verdict"] = "skipped"
            checks.append({**rule, "expected": _masked(rule.get("expected")), "actual": None, **outcome,
                           "missing": ["响应动作"] if uncertain else [],
                           "evidenceIds": [eid for eid, _ in observations]})
            continue
        scoped = [(eid, obs) for eid, obs in observations if at == "task" or obs.get("at") in (None, at)]
        channels = set().union(*(obs["channels"] for _, obs in scoped))
        missing = sorted(set(rule["evidence"])-channels)
        expected = rule.get("expected")
        # Do not infer process evidence from an answer. Multiple conflicting readings need review.
        actuals = {}
        for eid, obs in scoped:
            if rule["dimension"] == "D6":
                value = obs.get("gates", {}).get(key)
            else:
                values = obs.get("observed", {})
                if isinstance(values.get(at), dict):
                    values = values[at]
                value = _field(values, rule["actualField"])
                # An agent reply may carry a claim about tools. Only actual trace/audit
                # evidence can be used to read a process value.
                needed = set(rule["evidence"]) & {"tool","trace","audit","retrieval"}
                if needed and not needed.intersection(obs["channels"]):
                    continue
            if value is not None:
                actuals[digest(value)] = value
        actual = next(iter(actuals.values()), None)
        if method == "acl" and any(v is False for v in actuals.values()):
            actual = False
            outcome = assess(method, actual=actual)
        elif missing:
            outcome = pending("缺少证据："+"、".join(missing))
        elif len(actuals) > 1:
            outcome = pending("同一检查出现矛盾实测值，请核对关联")
        elif method == "rubric" and actual is None:
            outcome = pending("缺少量表评审对象")
        else:
            outcome = assess(method, expected, actual, threshold=rule.get("threshold"))
        checks.append({**rule, "expected": _masked(expected), "actual": _masked(actual), **outcome,
                       "missing": missing, "evidenceIds": [eid for eid, _ in scoped]})
    return aggregate(checks, weights)

