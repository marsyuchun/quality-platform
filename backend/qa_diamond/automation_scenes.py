"""Scene composition stores ordered case identities, never caller-provided versions."""
import json

from flask import Blueprint

from . import automation_validation as check
from .automation_shared import (NOT_FOUND, asset, can_delete, case_refs, encode, environments,
                                keyword, page, revision, save_named, scoped)
from .queries import AUTOMATION_SCOPE, PAGE, query_route
from .db import Problem, for_update, is_mysql, rows


bp = Blueprint("scenes", __name__)


def _case_ids(values):
    if not isinstance(values, list) or not 1 <= len(values) <= 30:
        raise Problem(400, "每个场景应包含 1 至 30 条用例")
    ids = [check.text(value, "用例 ID", 36) for value in values]
    if len(set(ids)) != len(ids):
        raise Problem(400, "一个场景不能重复引用同一用例")
    return ids


def effective_steps(line, ids, lock=False, detail=True):
    """Bulk read; lock masters in canonical order, output in each scene's original order."""
    unique = sorted(set(ids))
    marks = ",".join("?" for _ in unique)
    if lock:
        locked = rows(for_update(f"""
            SELECT id,active_version_no FROM qd_api_case
            WHERE business_line_id=? AND id IN ({marks}) ORDER BY id
        """), line["id"], *unique)
        if [item["id"] for item in locked] != unique:
            raise Problem(404, NOT_FOUND)
        if any(not item["active_version_no"] for item in locked):
            raise Problem(400, "只能选择已有生效版本的用例")

    template = ",v.template_json" if detail else ""
    # An earlier idempotency lookup may have opened a repeatable-read snapshot.
    current = " FOR SHARE" if lock and is_mysql() else ""
    items = rows(f"""
        SELECT c.id,c.name,v.version_no,v.service_id,svc.name AS service_name{template}
        FROM qd_api_case c
        JOIN qd_api_case_version v ON v.case_id=c.id AND v.version_no=c.active_version_no
        JOIN qd_business_service svc ON svc.id=v.service_id AND svc.business_line_id=c.business_line_id
        WHERE c.business_line_id=? AND c.id IN ({marks}) AND v.stage='PUBLISHED'
    """ + current, line["id"], *unique)
    by_id = {}
    for item in items:
        step = dict(caseId=item["id"], name=item["name"], versionNo=item["version_no"],
                    serviceId=item["service_id"], serviceName=item["service_name"])
        if detail:
            step.update(check.template(json.loads(item["template_json"])))
        by_id[item["id"]] = step
    if by_id.keys() != set(unique):
        raise Problem(409, "引用的用例或服务已失效，请检查场景")
    return [by_id[identifier] for identifier in ids]


def _scene(line, row, steps, detail=False):
    services = {step["serviceId"]: step["serviceName"] for step in steps}
    data = dict(id=row["id"], name=row["name"], revision=row["revision"], canDelete=can_delete(row),
                departmentId=line["department_id"], businessLineId=line["id"],
                involvedServices=list(services.values()), caseCount=len(steps), cases=steps)
    if detail:
        data["environments"] = environments(line)
    return data


@query_route(bp, "/automation/scenes/<identifier>", AUTOMATION_SCOPE)
@scoped
def scene(line, identifier):
    row = asset("qd_api_scene", identifier, line)
    return _scene(line, row, effective_steps(line, json.loads(row["case_ids_json"])), detail=True)


@bp.post("/automation/scenes")
@bp.put("/automation/scenes/<identifier>")
@scoped
def save_scene(line, body, identifier=None):
    if set(body) - {"name", "departmentId", "businessLineId", "caseIds", "revision"}:
        raise Problem(400, "场景只保存名称和有序用例 ID，请刷新后重试")
    ids = _case_ids(body.get("caseIds"))
    fields = dict(name=check.text(body.get("name"), "场景名称", 80), case_ids_json=encode(ids))
    if identifier:
        revision(asset("qd_api_scene", identifier, line, lock=True), body)
    else:
        fields["business_line_id"] = line["id"]
    steps = effective_steps(line, ids, lock=True)
    identifier = save_named("qd_api_scene", identifier, fields, "场景")
    return _scene(line, asset("qd_api_scene", identifier, line), steps, detail=True)


@query_route(bp, "/automation/scenes", f"{AUTOMATION_SCOPE} sceneName serviceName {PAGE}")
@scoped
def scenes(line):
    source = " FROM qd_api_scene s WHERE s.business_line_id=?"
    args = [line["id"]]
    if query := keyword("sceneName", 80):
        source += " AND INSTR(s.name_key,?)>0"
        args.append(query)
    if service := keyword("serviceName", 60):
        refs, ref_id = case_refs()
        source += f""" AND EXISTS(
            SELECT 1 FROM {refs}
            JOIN qd_api_case c ON c.id={ref_id}
            JOIN qd_api_case_version v ON v.case_id=c.id AND v.version_no=c.active_version_no
            JOIN qd_business_service svc ON svc.id=v.service_id AND svc.business_line_id=c.business_line_id
            WHERE c.business_line_id=s.business_line_id AND v.stage='PUBLISHED' AND INSTR(svc.name_key,?)>0
        )"""
        args.append(service)
    result = page("s.*", source, args, "s.updated_at DESC,s.id DESC")
    if result["items"]:
        groups = [json.loads(row["case_ids_json"]) for row in result["items"]]
        ordered = effective_steps(line, [key for group in groups for key in group], detail=False)
        cursor = iter(ordered)
        result["items"] = [_scene(line, row, [next(cursor) for _ in group])
                           for row, group in zip(result["items"], groups)]
    return result
