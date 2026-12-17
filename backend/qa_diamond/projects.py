"""Read the retained project directory, requirements and defects within account grants."""

import json
import re
from urllib.parse import quote

from flask import Blueprint, g, request

from .auth import admin, json_body, project_clause
from .db import Problem, camel, execute, is_mysql, one, paged, rows, transaction
from .requirement_fields import (
    TEXT_FILTERS, extra_columns, requirement_profiles, statuses, user_columns,
    validate_columns, validate_filters,
)


bp = Blueprint("projects", __name__)
PROJECT_NUMBER = "COALESCE(NULLIF(p.code,''),p.external_id)"
DIRECTORY = " FROM qd_project p JOIN qd_project_scope s ON s.project_id=p.id WHERE "
WORKBENCH_COLUMNS = (
    "w.id,w.serial_number,w.external_id,w.subject,p.name AS project_name,"
    "w.source_status,w.owner_name,w.source_modified"
)
SUMMARY_COLUMNS = (
    "w.id,w.source_id,w.project_id,w.external_id,w.category,w.serial_number,w.subject,"
    "w.source_status,w.owner_name,w.source_modified,w.synced_at,w.workitem_type_id,w.priority,"
    "w.first_synced_at,w.updated_at,p.name AS project_name"
)
REQUIREMENT_COLUMNS = (
    SUMMARY_COLUMNS + ",w.frontend_developer,w.backend_developer,w.test_owner,w.planned_finish,"
    "w.test_submission_date,w.relations_synced_at,w.relations_stale,w.extra_fields_json"
)
DETAIL_COLUMNS = REQUIREMENT_COLUMNS + ",w.raw_fields_json"


def _page(columns, scope, order, args):
    try:
        page = int(request.args.get("page", 1))
        size = int(request.args.get("pageSize", 20))
    except ValueError:
        raise Problem(400, "页码和每页数量必须为整数") from None
    if page > 2_147_483_647:
        raise Problem(400, "页码超出范围")
    result = paged(f"SELECT {columns}{scope} ORDER BY {order}", "SELECT COUNT(*)" + scope, args, page, size)
    result["items"] = [camel(record) for record in result["items"]]
    return result


@bp.get("/projects")
def projects():
    args = []
    scope = DIRECTORY + project_clause("p.id", args)
    keyword = request.args.get("q", "").strip()
    if keyword:
        scope += f" AND INSTR(LOWER({PROJECT_NUMBER}),LOWER(?))>0"
        args.append(keyword)
    return _page(PROJECT_NUMBER + " AS project_number,p.synced_at", scope, "project_number,p.id", args)


@bp.get("/projects/options")
def project_options():
    args = []
    scope = DIRECTORY + project_clause("p.id", args)
    selection = request.args.get("scope", "business")
    if selection == "directory":
        admin()
    elif selection == "business":
        scope += " AND s.business_visible=TRUE"
    else:
        raise Problem(400, "无效的项目选择范围")
    result = _page("p.id,p.name,p.code,s.default_eligible", scope, "p.name,p.id", args)
    for project in result["items"]:
        project["defaultEligible"] = bool(project["defaultEligible"])
    return result


def business_scope(project_id=""):
    args = []
    where = project_clause("p.id", args)
    where += " AND EXISTS (SELECT 1 FROM qd_project_scope s WHERE s.project_id=p.id AND s.business_visible=TRUE)"
    if project_id:
        where += " AND p.id=?"
        args.append(project_id)
    return where, args


def _checked_scope(project_id):
    where, args = business_scope(project_id)
    if project_id and not one("SELECT p.id FROM qd_project p WHERE " + where, *args):
        raise Problem(404, "记录不存在或无权访问")
    return where, args


def _view():
    value = request.args.get("view") or "all"
    if value not in ("all", "follow"):
        raise Problem(400, "需求视图只能为 all 或 follow")
    return value


def _list_items(category, project_id, columns):
    where, args = business_scope(project_id)
    scope = " FROM qd_workitem w JOIN qd_project p ON p.id=w.project_id WHERE w.category=? AND " + where
    args.insert(0, category)
    options = rows("SELECT DISTINCT w.source_status" + scope +
                   " AND TRIM(w.source_status)<>'' ORDER BY w.source_status", *args)
    selected = statuses(request.args.getlist("status"))
    if selected:
        marks = ",".join("?" for _ in selected)
        scope += f" AND w.source_status IN ({marks})"
        args.extend(selected)
    keyword = request.args.get("q", "").strip()
    if keyword:
        scope += (" AND (INSTR(LOWER(w.subject),LOWER(?))>0"
                  " OR INSTR(LOWER(COALESCE(NULLIF(w.serial_number,''),w.external_id)),LOWER(?))>0)")
        args.extend([keyword, keyword])
    if category == "Req":
        fields = (*TEXT_FILTERS, "plannedFinishFrom", "plannedFinishTo")
        filters = validate_filters({key: request.args[key] for key in fields if key in request.args})
        for key, column in TEXT_FILTERS.items():
            if key in filters:
                scope += f" AND INSTR(LOWER(w.{column}),LOWER(?))>0"
                args.append(filters[key])
        for key, operator in (("plannedFinishFrom", ">="), ("plannedFinishTo", "<=")):
            if key in filters:
                scope += f" AND w.planned_finish {operator} ?"
                args.append(filters[key])
    result = _page(columns, scope, "w.source_modified DESC,w.id", args)
    result["statusOptions"] = [item["source_status"] for item in options]
    return result


@bp.get("/defects")
def defects():
    return _list_items("Bug", request.args.get("projectId", "").strip(), SUMMARY_COLUMNS)


def _versions(raw, extra):
    snapshot = (raw or "").strip()
    versions = json.loads(snapshot).get("versions") if snapshot else None
    return versions if versions is not None else extra.get("native:versions")


@bp.get("/requirements")
def requirements():
    project_id = request.args.get("projectId", "").strip()
    view = _view()
    include_versions = request.args.get("includeVersions", "").lower() == "true"
    if request.args.get("summary", "").lower() == "true":
        # The portal has a fixed layout, independent of personal column settings.
        select = WORKBENCH_COLUMNS + (",w.raw_fields_json,w.extra_fields_json" if include_versions else "")
        result = _list_items("Req", project_id, select)
        if include_versions:
            for item in result["items"]:
                extra = json.loads(item.pop("extraFieldsJson") or "{}")
                item["versions"] = _versions(item.pop("rawFieldsJson"), extra)
        return result

    profiles = requirement_profiles(*business_scope(project_id))
    columns = user_columns(g.user["id"], project_id, view, profiles)
    visible = {column["key"] for column in columns if column["visible"]}
    select = DETAIL_COLUMNS if include_versions else REQUIREMENT_COLUMNS
    result = _list_items("Req", project_id, select)
    for item in result["items"]:
        fields = profiles.get((item["projectId"], item["workitemTypeId"] or ""), [])
        extra = json.loads(item.pop("extraFieldsJson") or "{}")
        if include_versions:
            item["versions"] = _versions(item.pop("rawFieldsJson"), extra)
        item["relationsStale"] = bool(item["relationsStale"])
        item["extraFields"] = {
            field["key"]: extra[field["key"]] for field in fields
            if (field.get("listVisible") or field["key"] in visible) and field["key"] in extra
        }
    result["columns"] = columns
    result["extraColumns"] = extra_columns(
        field for fields in profiles.values() for field in fields if field.get("listVisible")
    )
    return result


@bp.put("/requirements/columns")
def save_columns():
    project_id = request.args.get("projectId", "").strip()
    view = _view()
    body = json_body()
    if "visibleKeys" not in body:
        raise Problem(400, "请提供 visibleKeys 展示列")
    keys = body["visibleKeys"]
    args = (g.user["id"], project_id, view)
    with transaction():
        scope = _checked_scope(project_id)
        if keys is None:
            execute("DELETE FROM qd_requirement_list_preference WHERE user_id=? AND project_scope=? AND view_key=?", *args)
        else:
            validate_columns(keys, requirement_profiles(*scope))
            update = ("ON DUPLICATE KEY UPDATE visible_keys_json=?" if is_mysql() else
                      "ON CONFLICT(user_id,project_scope,view_key) DO UPDATE SET visible_keys_json=?")
            stored = json.dumps(keys, ensure_ascii=False)
            execute("INSERT INTO qd_requirement_list_preference(user_id,project_scope,view_key,visible_keys_json) "
                    "VALUES(?,?,?,?) " + update, *args, stored, stored)
    return {"message": "已保存列设置"}


@bp.get("/requirements/follow-query")
def follow_query():
    project_id = request.args.get("projectId", "").strip()
    _checked_scope(project_id)
    saved = one("SELECT filters_json FROM qd_requirement_follow_query WHERE user_id=? AND project_scope=?",
                g.user["id"], project_id)
    return {"filters": json.loads(saved["filters_json"]) if saved else None}


@bp.put("/requirements/follow-query")
def save_follow_query():
    body = json_body()
    if set(body) != {"filters"}:
        raise Problem(400, "请提供 filters 查询条件")
    filters = validate_filters(body["filters"]) if body["filters"] is not None else None
    project_id = request.args.get("projectId", "").strip()
    user = g.user["id"]
    with transaction():
        _checked_scope(project_id)
        if filters is None:
            execute("DELETE FROM qd_requirement_follow_query WHERE user_id=? AND project_scope=?", user, project_id)
        else:
            stored = json.dumps(filters, ensure_ascii=False)
            update = ("ON DUPLICATE KEY UPDATE filters_json=?" if is_mysql() else
                      "ON CONFLICT(user_id,project_scope) DO UPDATE SET filters_json=?")
            execute("INSERT INTO qd_requirement_follow_query(user_id,project_scope,filters_json) "
                    "VALUES(?,?,?) " + update, user, project_id, stored, stored)
    return {"filters": filters}


def _detail_fields(record):
    item = camel(record)
    snapshot = (item.pop("rawFieldsJson") or "").strip()
    item.pop("extraFieldsJson")
    item["relationsStale"] = bool(item["relationsStale"])
    item["rawFieldsAvailable"] = bool(snapshot)
    item["rawFields"] = json.loads(snapshot) if snapshot else {}
    return item


def _detail(item_id, categories):
    args = [item_id, *categories]
    marks = ",".join("?" for _ in categories)
    scope = project_clause("w.project_id", args)
    record = one(f"SELECT {DETAIL_COLUMNS} FROM qd_workitem w JOIN qd_project p ON p.id=w.project_id "
                 f"WHERE w.id=? AND w.category IN ({marks}) AND " + scope, *args)
    if not record:
        raise Problem(404, "记录不存在或无权访问")
    return record


def _group_relations(records):
    """A work item may have several edges between the same pair of records."""
    grouped = {}
    for record in records:
        item = grouped.setdefault(record["id"], record)
        for key in ("subject", "serialNumber"):
            if not item.get(key) and record.get(key):
                item[key] = record[key]
        if item.get("category") in ("Workitem", "", None) and record.get("category") in ("Task", "Bug"):
            item["category"] = record["category"]
        types = item.setdefault("relationTypes", [])
        if record["relationType"] not in types:
            types.append(record["relationType"])
    return list(grouped.values())


def _requirement_url(record):
    project = one(
        "SELECT p.external_id,s.edition,s.base_url FROM qd_project p JOIN qd_source s ON s.id=p.source_id "
        "WHERE p.id=? AND p.source_id=?", record["project_id"], record["source_id"],
    )
    if not project or project["edition"] != "CENTRAL":
        return ""
    if not re.fullmatch(r"https://openapi-rdc\.aliyuncs\.com(?::443)?/?", project["base_url"].strip(), re.I):
        return ""
    if not project["external_id"].strip() or not record["external_id"].strip():
        return ""
    project_id = quote(project["external_id"], safe="")
    external_id = quote(record["external_id"], safe="")
    return f"https://devops.aliyun.com/projex/project/{project_id}/req/{external_id}"


@bp.get("/requirements/<item_id>")
def requirement_detail(item_id):
    record = _detail(item_id, ("Req",))
    item = _detail_fields(record)
    profile_key = (record["project_id"], record["workitem_type_id"] or "")
    profiles = requirement_profiles("p.id=? AND f.workitem_type_id=?", profile_key)
    fields = profiles.get(profile_key, [])
    extra = json.loads(record["extra_fields_json"] or "{}")
    item["extraFields"] = {field["key"]: extra[field["key"]] for field in fields if field["key"] in extra}
    item["extraColumns"] = extra_columns(fields)
    args = [item_id]
    scope = project_clause("w.project_id", args)
    related = rows(
        f"SELECT {DETAIL_COLUMNS},r.relation_type FROM qd_relation r "
        "JOIN qd_workitem w ON w.id=r.target_id JOIN qd_project p ON p.id=w.project_id "
        "WHERE r.requirement_id=? AND " + scope + " ORDER BY w.category,w.serial_number,w.id,r.relation_type", *args,
    )
    item["related"] = _group_relations(_detail_fields(row) for row in related)
    item["sourceRequirementUrl"] = _requirement_url(record)
    unavailable = rows(
        "SELECT target_external_id AS id,target_external_id AS external_id,resource_type AS category,"
        "subject,serial_number,relation_type,error_code,synced_at FROM qd_unavailable_relation "
        "WHERE requirement_id=? ORDER BY target_external_id,relation_type", item_id,
    )
    item["unavailableRelations"] = _group_relations(
        dict(camel(row), accessDenied=True, sourceRequirementUrl=item["sourceRequirementUrl"]) for row in unavailable
    )
    return item


def _related_requirements(item_id, categories):
    item = _detail_fields(_detail(item_id, categories))
    args = [item_id]
    scope = project_clause("w.project_id", args)
    related = rows(
        f"SELECT {SUMMARY_COLUMNS},r.relation_type FROM qd_relation r "
        "JOIN qd_workitem w ON w.id=r.requirement_id JOIN qd_project p ON p.id=w.project_id "
        "WHERE r.target_id=? AND w.category='Req' AND " + scope + " ORDER BY w.serial_number,w.id,r.relation_type", *args,
    )
    item["requirements"] = _group_relations(camel(row) for row in related)
    return item


@bp.get("/defects/<item_id>")
def defect_detail(item_id):
    return _related_requirements(item_id, ("Bug",))


@bp.get("/workitems/<item_id>")
def workitem_detail(item_id):
    return _related_requirements(item_id, ("Task", "Bug"))
