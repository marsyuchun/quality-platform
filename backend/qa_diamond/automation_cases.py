"""Versioned, reviewable API case templates. All mutations lock the stable case row."""
import json

from flask import Blueprint, g

from . import automation_validation as check
from .automation_shared import (NOT_FOUND, asset, case_refs, encode, json_field, keyword,
                                page, revision, save_named, scoped)
from .queries import AUTOMATION_SCOPE, PAGE, query_params, query_route
from .db import Problem, api_value, audit, execute, now, one, rows


bp = Blueprint("cases", __name__)
STAGES = ("DRAFT", "IN_REVIEW", "REJECTED", "APPROVED", "PUBLISHED")


def _version(row):
    return dict(versionNo=row["version_no"], serviceId=row["service_id"], serviceName=row["service_name"],
                template=json.loads(row["template_json"]), stage=row["stage"], authorId=row["author_id"],
                author=row["author"], reviewLog=json.loads(row["review_log_json"]),
                createdAt=api_value(row["created_at"]), updatedAt=api_value(row["updated_at"]),
                publishedAt=api_value(row["published_at"]))


def _versions(line, condition, *args):
    return rows("""
        SELECT v.*,svc.name AS service_name,u.display_name AS author
        FROM qd_api_case_version v
        JOIN qd_api_case c ON c.id=v.case_id
        JOIN qd_business_service svc ON svc.id=v.service_id AND svc.business_line_id=c.business_line_id
        JOIN qd_user u ON u.id=v.author_id
        WHERE c.business_line_id=? AND """ + condition + " ORDER BY v.case_id,v.version_no DESC", line["id"], *args)


def _case_rows(line, records, history=False):
    if not records:
        return []
    items = {r["id"]: dict(id=r["id"], name=r["name"], revision=r["revision"],
                            activeVersion=None, pendingVersion=None) for r in records}
    active = {r["id"]: r["active_version_no"] for r in records}
    expr = "c.id IN (" + ",".join("?" for _ in items) + ")"
    if history:
        for item in items.values():
            item["history"] = []
    else:
        expr += " AND (v.version_no=c.active_version_no OR v.stage<>'PUBLISHED')"
    for row in _versions(line, expr, *items):
        item = items[row["case_id"]]
        version = _version(row)
        if row["stage"] != "PUBLISHED":
            item["pendingVersion"] = version
        elif row["version_no"] == active[row["case_id"]]:
            item["activeVersion"] = version
        elif history:
            item["history"].append(version)
    for item in items.values():
        display = item["activeVersion"] or item["pendingVersion"]
        item["parameterCount"] = len(check.template_keys(display["template"])) if display else 0
        pending = item["pendingVersion"]
        if not pending:
            actions = ["NEW_VERSION"]
        elif pending["authorId"] == g.user["id"]:
            actions = {"DRAFT": ["EDIT", "SUBMIT"], "REJECTED": ["EDIT"], "APPROVED": ["PUBLISH"]}.get(pending["stage"], [])
        else:
            actions = ["REVIEW"] if pending["stage"] == "IN_REVIEW" else []
        item["actions"] = actions
    return list(items.values())


@query_route(bp, "/automation/cases", f"{AUTOMATION_SCOPE} q serviceId stage effectiveOnly {PAGE}")
@scoped
def cases(line):
    query = keyword()
    service = query_params.get("serviceId")
    stage = query_params.get("stage")
    effective = query_params.get("effectiveOnly", "false").lower()
    if effective not in ("true", "false", "0", "1") or (stage and stage not in STAGES):
        raise Problem(400, "用例状态筛选无效")
    args = [line["id"]]
    source = " FROM qd_api_case c WHERE c.business_line_id=?"
    if query or service or stage or effective in ("true", "1"):
        source += """ AND EXISTS(SELECT 1 FROM qd_api_case_version v
            JOIN qd_business_service svc ON svc.id=v.service_id
            WHERE v.case_id=c.id AND svc.business_line_id=c.business_line_id"""
        if effective in ("true", "1"):
            source += " AND v.version_no=c.active_version_no AND v.stage='PUBLISHED'"
        else:
            source += " AND (v.version_no=c.active_version_no OR v.stage<>'PUBLISHED')"
        if query:
            path = json_field("v.template_json", "path")
            source += f" AND (INSTR(c.name_key,?)>0 OR INSTR(LOWER({path}),?)>0)"
            args.extend((query, query))
        if service:
            source += " AND v.service_id=?"
            args.append(service)
        if stage:
            source += " AND v.stage=?"
            args.append(stage)
        source += ")"
    result = page("c.*", source, args, "c.updated_at DESC,c.id DESC")
    result["items"] = _case_rows(line, result["items"])
    return result


def _detail(line, identifier):
    case = asset("qd_api_case", identifier, line)
    item, = _case_rows(line, [case], history=True)
    refs, ref_id = case_refs()
    item["scenes"] = rows(f"""
        SELECT s.id,s.name FROM qd_api_scene s
        WHERE s.business_line_id=? AND EXISTS (SELECT 1 FROM {refs} WHERE {ref_id}=?)
        ORDER BY s.name,s.id
    """, line["id"], identifier)
    return item


@query_route(bp, "/automation/cases/<identifier>", AUTOMATION_SCOPE)
@scoped
def detail(line, identifier):
    return _detail(line, identifier)


@query_route(bp, "/automation/cases/<identifier>/versions/<int:n>", AUTOMATION_SCOPE)
@scoped
def version_detail(line, identifier, n):
    asset("qd_api_case", identifier, line)
    check.number(n, "版本号", 1, 2147483647)
    versions = _versions(line, "v.case_id=? AND v.version_no=?", identifier, n)
    if not versions:
        raise Problem(404, NOT_FOUND)
    return _version(versions[0])


def _event(action, at, rev, comment=""):
    return dict(actorId=g.user["id"], actor=g.user["display_name"], at=api_value(at),
                action=action, revision=rev, comment=comment)


def _new_version(line, body, identifier, n, rev):
    service_id = check.text(body.get("serviceId"), "服务 ID", 36)
    asset("qd_business_service", service_id, line)
    template = check.template(body.get("template"))
    at = now()
    execute("""
        INSERT INTO qd_api_case_version(case_id,version_no,service_id,template_json,stage,author_id,
                                         review_log_json,created_at,updated_at)
        VALUES(?,?,?,?,'DRAFT',?,?,?,?)
    """, identifier, n, service_id, encode(template), g.user["id"], encode([_event("CREATED", at, rev)]), at, at)
    audit(g.user["id"], "CREATE_API_CASE_VERSION", f"{identifier}:{n}")
    return _detail(line, identifier)


@bp.post("/automation/cases")
@scoped
def new_case(line, body):
    fields = dict(name=check.text(body.get("name"), "用例名称", 80), business_line_id=line["id"])
    identifier = save_named("qd_api_case", None, fields, "用例")
    return _new_version(line, body, identifier, 1, 1)


@bp.post("/automation/cases/<identifier>/versions")
@scoped
def new_version(line, identifier, body):
    case = asset("qd_api_case", identifier, line, lock=True)
    revision(case, body)
    active = case["active_version_no"]
    if not active or one("SELECT 1 FROM qd_api_case_version WHERE case_id=? AND stage<>'PUBLISHED'", identifier):
        raise Problem(409, "已有未发布版本")
    execute("UPDATE qd_api_case SET revision=revision+1,updated_at=? WHERE id=?", now(), identifier)
    return _new_version(line, body, identifier, active + 1, case["revision"] + 1)


@bp.put("/automation/cases/<identifier>/versions/<int:n>", defaults={"action": "edit"})
@bp.post("/automation/cases/<identifier>/versions/<int:n>/submit", defaults={"action": "submit"})
@bp.post("/automation/cases/<identifier>/versions/<int:n>/review", defaults={"action": "review"})
@bp.post("/automation/cases/<identifier>/versions/<int:n>/publish", defaults={"action": "publish"})
@scoped
def change_version(line, body, identifier, n, action):
    case = asset("qd_api_case", identifier, line, lock=True)
    revision(case, body)
    check.number(n, "版本号", 1, 2147483647)
    version = one("SELECT * FROM qd_api_case_version WHERE case_id=? AND version_no=?", identifier, n)
    if not version:
        raise Problem(404, NOT_FOUND)
    allowed = {"edit": ("DRAFT", "REJECTED"), "submit": ("DRAFT",),
               "review": ("IN_REVIEW",), "publish": ("APPROVED",)}
    if version["stage"] not in allowed[action]:
        raise Problem(409, "当前用例版本状态不允许该操作")
    if action == "review":
        if version["author_id"] == g.user["id"]:
            raise Problem(403, "不能评审自己编写的版本")
    elif version["author_id"] != g.user["id"]:
        raise Problem(403, "只有该版本作者可以执行此操作")

    log = json.loads(version["review_log_json"])
    service_id = version["service_id"]
    template = json.loads(version["template_json"])
    at, comment = now(), ""
    if action == "edit":
        service_id = check.text(body.get("serviceId"), "服务 ID", 36)
        template = body.get("template")
        stage, event = "DRAFT", "UPDATED"
    elif action == "submit":
        stage, event = "IN_REVIEW", "SUBMITTED"
    elif action == "review":
        decision = body.get("decision")
        if decision not in ("APPROVE", "REJECT"):
            raise Problem(400, "请选择通过或驳回")
        comment = check.review_comment(body.get("comment", ""), required=decision == "REJECT")
        stage = event = "APPROVED" if decision == "APPROVE" else "REJECTED"
    else:
        if not log or log[-1]["action"] != "APPROVED" or log[-1]["actorId"] == version["author_id"]:
            raise Problem(409, "该版本需要由其他成员评审通过")
        stage = event = "PUBLISHED"

    asset("qd_business_service", service_id, line)
    template = check.template(template)
    log.append(_event(event, at, case["revision"] + 1, comment))
    execute("""
        UPDATE qd_api_case_version SET service_id=?,template_json=?,stage=?,review_log_json=?,
                                       updated_at=?,published_at=? WHERE case_id=? AND version_no=?
    """, service_id, encode(template), stage, encode(log), at, at if action == "publish" else None, identifier, n)
    execute("UPDATE qd_api_case SET revision=revision+1,active_version_no=?,updated_at=? WHERE id=?",
            n if action == "publish" else case["active_version_no"], at, identifier)
    audit(g.user["id"], f"{action.upper()}_API_CASE_VERSION", f"{identifier}:{n}")
    result = _detail(line, identifier)
    if action == "publish":
        result.update(replacedVersionNo=case["active_version_no"], affectedSceneCount=len(result["scenes"]))
    return result
