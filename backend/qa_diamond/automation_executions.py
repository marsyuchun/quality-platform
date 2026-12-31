"""One confirmed environment per execution. Results refer only to the frozen snapshot."""
from datetime import datetime, timedelta
import json
import re

from flask import Blueprint, g

from . import automation_validation as check
from .automation_scenes import effective_steps
from .automation_shared import (NOT_FOUND, asset, encode, environment, json_field, keyword,
                                page, revision, scoped)
from .queries import AUTOMATION_SCOPE, PAGE, query_params, query_route
from .db import BEIJING, Problem, api_value, audit, execute, for_update, is_mysql, now, one, rows, uid


bp = Blueprint("executions", __name__)


def _number(record):
    return f"{record['started_at']:%Y%m%d%H%M}-{record['run_order']:04d}"


def _state(record, at):
    if record["state"] == "RUNNING" and at >= record["expires_at"]:
        return "INTERRUPTED"
    return record["state"]


def _refs(steps):
    return [dict(caseId=item["caseId"], versionNo=item["versionNo"]) for item in steps]


def _assert_versions(expected, steps):
    if (not isinstance(expected, list) or not expected or
            any(not isinstance(v, dict) or set(v) != {"caseId", "versionNo"}
                or not isinstance(v["caseId"], str) or type(v["versionNo"]) is not int for v in expected)):
        raise Problem(400, "请提供预览中的有序用例版本")
    if expected != _refs(steps):
        raise Problem(409, "场景用例或生效版本已变更，请重新预览")


def _started(record, steps, replayed):
    return dict(id=record["id"], executionNo=_number(record), startedAt=api_value(record["started_at"]),
                state=_state(record, now()), replayed=replayed, versions=_refs(steps))


def _redacted_path(path):
    # Preserve placeholders, never copy literal query values to long-lived reports.
    route, separator, query = path.partition("?")
    fields = []
    for field in query.split("&"):
        name, equals, value = field.partition("=")
        if equals and value and not check.PLACEHOLDER.fullmatch(value):
            value = "***"
        fields.append(name + equals + value)
    return route + separator + "&".join(fields)


def _snapshot(line, scene, env, steps):
    results = [
        dict(caseId=step["caseId"], versionNo=step["versionNo"], name=step["name"],
             serviceId=step["serviceId"], serviceName=step["serviceName"], method=step["method"],
             path=_redacted_path(step["path"]), expectedStatus=step["expectedStatus"],
             actualStatus=None, failure=None, durationMs=None)
        for step in steps
    ]
    return dict(sceneId=scene["id"], name=scene["name"], sceneRevision=scene["revision"],
                departmentId=line["department_id"], departmentName=line["department_name"],
                businessLineId=line["id"], businessLineName=line["name"], actorId=g.user["id"],
                executor=g.user["display_name"], environmentId=env["id"], environmentName=env["name"],
                environmentRevision=env["revision"], results=results)


@bp.post("/automation/scenes/<identifier>/reports")
def retired(identifier):
    raise Problem(400, "已停用批次回传，请刷新页面并选择单一环境执行")


@bp.post("/automation/scenes/<identifier>/executions")
@scoped
def start(line, body, identifier):
    if set(body) - {"departmentId", "businessLineId", "requestId", "sceneRevision",
                    "environmentId", "environmentRevision", "expectedVersions"}:
        raise Problem(400, "一次只能选择一个环境并执行预览中的生效版本")
    request_id = check.text(body.get("requestId"), "启动请求 ID", 36)
    env_id = check.text(body.get("environmentId"), "环境 ID", 36)
    expected = body.get("expectedVersions")
    # authenticated_write holds the actor lock. Avoid a gap lock on a missing request.
    previous = one("SELECT * FROM qd_api_report WHERE actor_id=? AND request_id=?", g.user["id"], request_id)
    if previous:
        if previous["business_line_id"] != line["id"] or previous["department_id"] != line["department_id"]:
            raise Problem(404, NOT_FOUND)
        snapshot = json.loads(previous["snapshot_json"])
        if (previous["request_id"] != request_id or snapshot["sceneId"] != identifier
                or snapshot["environmentId"] != env_id):
            raise Problem(409, "该启动请求 ID 已用于其他执行")
        revision({"revision": previous["scene_revision"]}, body, "sceneRevision")
        revision({"revision": previous["environment_revision"]}, body, "environmentRevision")
        _assert_versions(expected, snapshot["results"])
        return _started(previous, snapshot["results"], True)

    scene = asset("qd_api_scene", identifier, line, lock=True)
    revision(scene, body, "sceneRevision")
    env = asset("qd_api_environment", env_id, line, lock=True)
    revision(env, body, "environmentRevision")
    steps = effective_steps(line, json.loads(scene["case_ids_json"]), lock=True)
    _assert_versions(expected, steps)
    check.preflight(steps, environment(env, line))
    snapshot = _snapshot(line, scene, env, steps)
    started, report_id = now(), uid()
    expires = started + timedelta(seconds=120 + (len(steps) * env["timeout_ms"] + 999) // 1000)
    execute("""
        INSERT INTO qd_api_report(id,request_id,department_id,business_line_id,scene_id,environment_id,
            scene_revision,environment_revision,actor_id,state,case_count,snapshot_json,started_at,expires_at)
        VALUES(?,?,?,?,?,?,?,?,?,'RUNNING',?,?,?,?)
    """, report_id, request_id, line["department_id"], line["id"], identifier, env_id, scene["revision"],
            env["revision"], g.user["id"], len(steps), encode(snapshot), started, expires)
    audit(g.user["id"], "START_API_EXECUTION", report_id)
    return _started(asset("qd_api_report", report_id, line), steps, False)


def _report(row, at, detail=True):
    data = json.loads(row["snapshot_json"])
    services = {item["serviceId"]: item["serviceName"] for item in data["results"]}
    if not detail:
        data.pop("results")
    passed, total = row["passed_count"], row["case_count"]
    result = rate = None
    if row["state"] == "COMPLETED":
        result = "PASSED" if passed == total else "PARTIAL" if passed else "FAILED"
        rate = round(100 * passed / total, 2)
    return dict(data, id=row["id"], executionNo=_number(row), startedAt=api_value(row["started_at"]),
                finishedAt=api_value(row["finished_at"]), state=_state(row, at), result=result,
                caseCount=total, passedCount=passed, successRate=rate, involvedServices=list(services.values()))


def _record(line, identifier, lock=False):
    sql = "SELECT * FROM qd_api_report WHERE id=? AND business_line_id=? AND department_id=?"
    row = one(for_update(sql) if lock else sql, identifier, line["id"], line["department_id"])
    if not row or row["id"] != identifier:
        raise Problem(404, NOT_FOUND)
    return row


@bp.put("/automation/executions/<identifier>/result")
@scoped
def finish(line, body, identifier):
    record = _record(line, identifier, lock=True)
    if record["actor_id"] != g.user["id"]:
        raise Problem(403, "仅执行人可以回传执行结果")
    at = now()
    if _state(record, at) == "INTERRUPTED":
        raise Problem(409, "执行已中断，不能补交结果")
    state = body.get("state")
    if state not in ("COMPLETED", "STOPPED") or "runs" in body or "batchId" in body:
        raise Problem(400, "请提交单次执行的完成或停止状态")
    snapshot = json.loads(record["snapshot_json"])
    steps = snapshot["results"]
    passed = None
    if state == "COMPLETED":
        results = check.results(steps, body.get("results"))
        passed = sum(not result["error"] for result in results)
    else:
        if body.get("results") not in (None, []):
            raise Problem(400, "停止执行不能提交结果")
        results = steps
    if record["state"] != "RUNNING":
        if state != record["state"] or results != steps:
            raise Problem(409, "执行已结束，不可覆盖原结果")
        return _report(record, at)
    snapshot["results"] = results
    execute("""
        UPDATE qd_api_report SET state=?,passed_count=?,finished_at=?,snapshot_json=? WHERE id=?
    """, state, passed, at, encode(snapshot), identifier)
    audit(g.user["id"], "FINISH_API_EXECUTION" if state == "COMPLETED" else "STOP_API_EXECUTION", identifier)
    return _report(_record(line, identifier), at)


@query_route(bp, "/automation/reports/<identifier>", AUTOMATION_SCOPE)
@scoped
def detail(line, identifier):
    return _report(_record(line, identifier), now())


def _timestamp(key):
    try:
        stamp = int(query_params[key])
        # DATETIME has second precision. Round both bounds up for a half-open interval.
        return datetime.fromtimestamp((stamp + 999) // 1000, BEIJING).replace(tzinfo=None)
    except (ValueError, OSError, OverflowError):
        raise Problem(400, "时间筛选参数无效") from None


def _service_match(by_id):
    if is_mysql():
        table = """JSON_TABLE(r.snapshot_json, '$.results[*]' COLUMNS (
            service_id VARCHAR(36) PATH '$.serviceId', service_name VARCHAR(60) PATH '$.serviceName')) refs"""
        field = "refs.service_id" if by_id else "refs.service_name"
    else:
        table = "json_each(r.snapshot_json,'$.results') refs"
        field = json_field("refs.value", "serviceId" if by_id else "serviceName")
    predicate = field + "=?" if by_id else "INSTR(LOWER(" + field + "),?)>0"
    return f"EXISTS(SELECT 1 FROM {table} WHERE {predicate})"


def _number_expression():
    if is_mysql():
        return ("CONCAT(DATE_FORMAT(r.started_at,'%Y%m%d%H%i'),'-',"
                "LPAD(r.run_order,GREATEST(4,LENGTH(r.run_order)),'0'))")
    return "strftime('%Y%m%d%H%M',r.started_at) || printf('-%04d',r.run_order)"


def _filters(at):
    where, args = [], []
    state = query_params.get("state")
    if state in ("INTERRUPTED", "RUNNING"):
        where.append("r.state='RUNNING' AND r.expires_at " + ("<=?" if state == "INTERRUPTED" else ">?"))
        args.append(at)
    elif state in ("STOPPED", "COMPLETED"):
        where.append("r.state=?")
        args.append(state)
    elif state:
        raise Problem(400, "执行状态无效")
    if actor := query_params.get("actorId"):
        where.append("r.actor_id=?")
        args.append(actor)
    if env := query_params.get("environmentId"):
        where.append(json_field("r.snapshot_json", "environmentId") + "=?")
        args.append(env)
    if service := query_params.get("serviceId"):
        where.append(_service_match(True))
        args.append(service)
    bounds = {key: _timestamp(key) for key in ("from", "to") if query_params.get(key)}
    if len(bounds) == 2 and bounds["from"] >= bounds["to"]:
        raise Problem(400, "时间范围结束点应晚于开始点")
    for key, comparison in (("from", ">="), ("to", "<")):
        if key in bounds:
            where.append(f"r.started_at{comparison}?")
            args.append(bounds[key])
    if number := query_params.get("executionNo"):
        match = re.fullmatch(r"[0-9]{12}-([0-9]{4,10})", number)
        if not match:
            raise Problem(400, "执行 ID 格式无效")
        where.append("r.run_order=? AND " + _number_expression() + "=?")
        args.extend([int(match[1]), number])
    if query := keyword():
        name = json_field("r.snapshot_json", "name")
        where.append(f"(INSTR(LOWER({name}),?)>0 OR INSTR({_number_expression()},?)>0 OR {_service_match(False)})")
        args.extend([query] * 3)
    return "".join(" AND " + clause for clause in where), args


def _options(line, source, args):
    # Keep options for deleted environments. The immutable snapshot holds the original IDs.
    actor = json_field("r.snapshot_json", "executor")
    env_id = json_field("r.snapshot_json", "environmentId")
    env_name = json_field("r.snapshot_json", "environmentName")
    # Use the most recent known display names, even after an environment was renamed.
    actors = rows(f"SELECT r.actor_id AS id,{actor} AS name FROM qd_api_report r "
                  "WHERE r.run_order IN (SELECT MAX(r.run_order)" + source + " GROUP BY r.actor_id) ORDER BY name", *args)
    envs = rows("SELECT id,name FROM qd_api_environment WHERE business_line_id=? ORDER BY name,id", line["id"])
    historical = rows(f"SELECT {env_id} AS id,{env_name} AS name FROM qd_api_report r "
                      "WHERE r.run_order IN (SELECT MAX(r.run_order)" + source +
                      f" AND r.environment_id IS NULL GROUP BY {env_id}) ORDER BY name", *args)
    envs.extend(dict(id=env["id"], name=env["name"] + "（历史）") for env in historical)
    return actors, envs


@query_route(bp, "/automation/reports",
             f"{AUTOMATION_SCOPE} q state result actorId environmentId serviceId from to executionNo {PAGE}")
@scoped
def reports(line):
    at = now()
    source = " FROM qd_api_report r WHERE r.department_id=? AND r.business_line_id=?"
    args = [line["department_id"], line["id"]]
    actors, environments = _options(line, source, args)
    where, filters = _filters(at)
    source += where
    args += filters
    states = {"PASSED": "r.passed_count=r.case_count", "FAILED": "r.passed_count=0",
              "PARTIAL": "r.passed_count>0 AND r.passed_count<r.case_count"}
    result = query_params.get("result")
    if result and result not in states:
        raise Problem(400, "执行结果无效")
    columns = [f"COUNT(CASE WHEN {expr} THEN 1 END) AS n_{name}" for name, expr in states.items()]
    counts = one("SELECT COUNT(*) AS n_ALL," + ",".join(columns) + source, *args)
    counts = {key[2:].upper(): value for key, value in counts.items()}
    if result:
        source += " AND " + states[result]
    data = page("r.*", source, args, "r.started_at DESC,r.run_order DESC", counts[result or "ALL"])
    data.update(counts=counts, actors=actors, environments=environments)
    data["items"] = [_report(row, at, detail=False) for row in data["items"]]
    return data
