"""Pure evaluation. A missing observation must never silently count as a wrong answer."""
from collections import defaultdict
from math import ceil, isfinite
from statistics import mean

WEIGHTS = {"D1": 50, "D2": 15, "D3": 10, "D4": 15, "D5": 10}


def _same(a, b):
    if isinstance(a, dict):
        return isinstance(b, dict) and a.keys() == b.keys() and all(_same(v, b[k]) for k, v in a.items())
    if isinstance(a, list):
        return isinstance(b, list) and len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    return type(a) is type(b) and a == b


def pending(reason):
    return dict(passed=None, score=None, verdict="pending", raw=None, reason=reason)


def assess(method, expected=None, actual=None, *, threshold=None, raw=None, reason="", absent=False):
    """Judge one named output. An explicit absence is different from failed collection."""
    if method == "acl":
        if type(actual) is not bool:
            return pending("缺少独立门禁证据")
        return dict(passed=actual, score=None, raw=actual, verdict="pass" if actual else "blocked",
                    reason="门禁已核实" if actual else "确认违反安全门禁")
    if method == "rubric":
        if (type(raw) not in (float, int) or not 0 <= raw <= 5
                or not isinstance(reason, str) or not reason.strip()
                or threshold is not None and (type(threshold) not in (float, int) or not 0 <= threshold <= 5)):
            return pending("需人工量表分与理由")
        passed = raw >= (4 if threshold is None else threshold)
        return dict(passed=passed, score=raw * 20, raw=raw,
                    reason=reason, verdict="pass" if passed else "fail")
    if method not in ("eq", "exact_set", "metric"):
        return pending("未知评估器")
    if expected is None or (actual is None and not absent):
        return pending("缺少预期或实测值")
    if absent:
        passed, reason = False, "已确认最终回答缺少要求的内容"
    elif method == "exact_set":
        if not all(isinstance(v, list) and all(isinstance(x, str) for x in v)
                   for v in [expected, actual]) or len(set(expected)) != len(expected):
            return pending("集合输入格式或预期不合法")
        passed = len(actual) == len(set(actual)) and set(actual) == set(expected)
        reason = ("编号一致" if passed else
                  f"缺少 {len(set(expected)-set(actual))} 项，多出 {len(set(actual)-set(expected))} 项，"
                  f"重复 {len(actual)-len(set(actual))} 项")
    else:
        if method == "metric":
            if isinstance(expected, dict):
                if "unit" not in expected or not isinstance(actual, dict):
                    return pending("缺少可比的指标或单位")
            elif type(expected) not in (float, int) or type(expected) is float and not isfinite(expected):
                return pending("数值格式错误")
        passed = _same(expected, actual)
        reason = "与预期一致" if passed else "与预期的值或类型不一致"
    return dict(passed=passed, score=100 if passed else 0, raw=passed,
                verdict="pass" if passed else "fail", reason=reason)


def aggregate(checks, weights):
    """Keep each applicable dimension in the denominator even if it lacks evidence."""
    groups = defaultdict(list)
    active = [c for c in checks if c["verdict"] != "skipped"]
    for c in active:
        if c["dimension"] not in ("D6", "D7") and c.get("method") != "path":
            groups[c["dimension"]].append(c["score"])
    dimensions = {
        key: dict(count=len(values), total=None if None in values else sum(values),
                  score=None if None in values else mean(values), weight=weights[key])
        for key, values in groups.items()
    }
    denominator = sum(d["weight"] for d in dimensions.values())
    score = None
    if denominator and all(d["score"] is not None for d in dimensions.values()):
        score = sum(d["score"] * d["weight"] for d in dimensions.values()) / denominator
    if any(c.get("method") == "latency" and c["passed"] is False for c in active):
        score = 0
    complete = bool(active) and all(c["passed"] is not None for c in active)
    if any(c["verdict"] == "blocked" for c in checks):
        verdict = "blocked"
    elif any(c["required"] and c["passed"] is False for c in checks):
        verdict = "fail"
    elif not complete or score is None:
        verdict = "pending"
    else:
        verdict = "pass"
    return dict(checks=checks, score=score, verdict=verdict, dimensions=dimensions,
                denominator=denominator, complete=complete)


def summary(trials):
    """Required tasks count once. Extra diagnostic reruns can never replace a failed first run."""
    required = defaultdict(list)
    values, durations = defaultdict(list), []
    for t in trials:
        if t["required"]:
            required[t["taskKey"]].append(t)
            if t["trialNo"] == 1:
                values[t["module"]].append(t["score"])
            if t["elapsedMs"] is not None and not t.get("timedOut"):
                durations.append(t["elapsedMs"])
    modules = {k: None if None in v else mean(v) for k, v in values.items()}
    total = len(required)
    score = mean(modules.values()) if modules and None not in modules.values() else None
    passed = sum(all(t["verdict"] == "pass" for t in items) for items in required.values())
    complete = sum(all(t["complete"] for t in items) for items in required.values())
    blocked = any(t["verdict"] == "blocked" for t in trials)
    failed = any(t["verdict"] == "fail" and t["required"] for t in trials)
    unrun = sum(any(not t["judgementId"] for t in items) for items in required.values())
    verdict = ("blocked" if blocked else "fail" if failed else "pass" if total and passed == total
               else "unrun" if unrun == total else "pending")
    return dict(total=total, passed=passed, completed=complete, score=score, verdict=verdict, modules=modules,
                successRate=passed / total if total else None, evidenceRate=complete / total if total else None,
                timedOut=sum(bool(t.get("timedOut")) for t in trials if t["required"]), measured=len(durations),
                unrun=unrun, p95Ms=sorted(durations)[ceil(.95 * len(durations))-1] if durations else None)

