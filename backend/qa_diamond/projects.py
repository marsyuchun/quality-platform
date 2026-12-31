"""Department-owned projects and independently scoped work items."""

import json
import re
from urllib.parse import quote

from flask import Blueprint, current_app, g, request

from .auth import admin, json_body
from .automation_shared import NOT_FOUND, payload, require_department
from .system import _admin_write
from .queries import PAGE, query_params, query_route
from .db import IntegrityError, audit, for_update, now, uid, Problem, camel, execute, is_mysql, one, paged, rows, transaction
from .requirement_fields import (
    TEXT_FILTERS, extra_columns, requirement_profiles, statuses, user_columns,
    validate_columns, validate_filters,
)


bp = Blueprint("projects", __name__)
PROJECT_NUMBER = "COALESCE(NULLIF(p.code,''),p.external_id)"
DIRECTORY = " FROM qd_project p JOIN qd_project_scope s ON s.project_id=p.id WHERE "
ITEM_DEPARTMENT = """w.department_id,w.department_revision,
    (SELECT d.name FROM qd_department d WHERE d.id=w.department_id) AS department_name,
    CASE WHEN w.department_id IS NULL THEN 'public' ELSE 'department' END AS visibility"""
WORKBENCH_COLUMNS = (
    "w.id,w.serial_number,w.external_id,w.subject,p.name AS project_name,"
    "w.source_status,w.owner_name,w.source_modified," + ITEM_DEPARTMENT
)
SUMMARY_COLUMNS = (
    "w.id,w.source_id,w.project_id,w.external_id,w.category,w.serial_number,w.subject,"
    "w.source_status,w.owner_name,w.source_modified,w.synced_at,w.workitem_type_id,w.priority,"
    "w.first_synced_at,w.updated_at,p.name AS project_name," + ITEM_DEPARTMENT
)
REQUIREMENT_COLUMNS = (
    SUMMARY_COLUMNS + ",w.frontend_developer,w.backend_developer,w.test_owner,w.planned_finish,"
    "w.test_submission_date,w.relations_synced_at,w.relations_stale,w.extra_fields_json"
)
DETAIL_COLUMNS = REQUIREMENT_COLUMNS + ",w.raw_fields_json"


def _page(columns, scope, order, args):
    try:
        page = int(query_params.get("page", 1))
        size = int(query_params.get("pageSize", 20))
    except ValueError:
        raise Problem(400, "页码和每页数量必须为整数") from None
    if page > 2_147_483_647:
        raise Problem(400, "页码超出范围")
    result = paged(f"SELECT {columns}{scope} ORDER BY {order}", "SELECT COUNT(*)" + scope, args, page, size)
    result["items"] = [camel(record) for record in result["items"]]
    return result


@bp.before_request
def validate_scope():
    if current_app.config["SCHEMA_VERSION"] not in ("26", "27"):
        raise Problem(503, "项目和工作项需要数据库 V26", "SCHEMA_UPGRADE_REQUIRED")
    departments = query_params.getlist("departmentId")
    if len(departments) > 1 or len(query_params.getlist("projectId")) > 1:
        raise Problem(400, "只能指定一个部门和一个项目")
    g.active_department = require_department(departments[0])["id"] if departments else None


def _directory_scope(*, unassigned=False):
    if unassigned:
        admin()
        if g.active_department:
            raise Problem(400, "不能同时选择部门和未归属")
        return "p.department_id IS NULL", []
    if g.active_department:
        return "p.department_id=?", [g.active_department]
    return ("1=1" if g.user["admin_flag"] else "1=0"), []


PROJECT_FIELDS = f"""p.id,p.name,p.code,{PROJECT_NUMBER} AS project_number,p.synced_at,
    COALESCE(p.updated_at,p.synced_at) AS updated_at,p.revision,p.department_id,
    (SELECT d.name FROM qd_department d WHERE d.id=p.department_id) AS department_name,
    CASE WHEN p.source_id IS NULL THEN 'manual' ELSE 'yunxiao' END AS origin"""
# Deletion checks cover every requirement, independent of department and status.
REQUIREMENTS = "SELECT 1 FROM qd_workitem WHERE category='Req'"


@query_route(bp, "/projects", f"departmentId unassigned q {PAGE}")
def projects():
    where, args = _directory_scope(unassigned=query_params.get("unassigned") == "true")
    scope = DIRECTORY + where
    keyword = query_params.get("q", "").strip()
    if keyword:
        scope += f" AND (INSTR(LOWER({PROJECT_NUMBER}),LOWER(?))>0 OR INSTR(LOWER(p.name),LOWER(?))>0)"
        args.extend([keyword, keyword])
    fields = PROJECT_FIELDS
    if g.user["admin_flag"]:
        fields += f",NOT EXISTS ({REQUIREMENTS} AND project_id=p.id) AS can_delete"
    result = _page(fields, scope, "project_number,p.id", args)
    if g.user["admin_flag"]:
        for item in result["items"]:
            item["canDelete"] = bool(item["canDelete"])
    return result


def _department_id(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 36:
        raise Problem(400, "请选择有效的所属部门")
    return require_department(value)["id"]


def _audit_move(kind, identifier, before, after):
    audit(g.user["id"], kind + "_DEPARTMENT", f"{identifier}:{before or '-'}:{after or '-'}")


def _project_body():
    if request.method == "POST" and request.query_string:
        raise Problem(400, "项目参数请仅通过 JSON 请求体提交")
    return payload()


def _lock_project(identifier, revision):
    if type(revision) is not int or revision <= 0:
        raise Problem(400, "项目修订号必须为正整数")
    # The project row also survives retirement. Only directory members are editable.
    project = one(for_update("SELECT id,department_id,revision FROM qd_project WHERE id=?"), identifier)
    if not project or project["id"] != identifier:
        raise Problem(404, NOT_FOUND)
    if not one(for_update("SELECT project_id FROM qd_project_scope WHERE project_id=?"), identifier):
        raise Problem(404, NOT_FOUND)
    if revision != project["revision"]:
        raise Problem(409, "项目已变更，请刷新后重试", "PROJECT_REVISION_CONFLICT")
    return project


@bp.post("/projects")
@bp.post("/projects/<identifier>/update")
@bp.put("/projects/<identifier>")
def save_project(identifier=None):
    with _admin_write():
        data = _project_body()
        creating = identifier is None
        if set(data) != {"departmentId", "name", "code" if creating else "revision"}:
            raise Problem(400, "请核对项目字段，编号和来源创建后不可变更")
        department = _department_id(data["departmentId"])
        name = data["name"]
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80:
            raise Problem(400, "项目名称应为 1 至 80 个字符")
        name = name.strip()
        if creating:
            raw = data["code"]
            if not isinstance(raw, str) or not re.fullmatch("[A-Za-z][A-Za-z0-9_-]{0,31}", raw.strip()):
                raise Problem(400, "项目编号需以英文字母开头，限 1 至 32 位字母、数字、下划线和短横线")
            code = raw.strip().upper()
            identifier = uid()
        else:
            old = _lock_project(identifier, data["revision"])
        try:
            if creating:
                execute("""INSERT INTO qd_project(id,name,code,source_status,department_id,updated_at)
                           VALUES(?,?,?,'',?,?)""", identifier, name, code, department, now())
                execute("""INSERT INTO qd_project_scope(project_id,business_visible,default_eligible)
                           VALUES(?,TRUE,FALSE)""", identifier)
            else:
                execute("""UPDATE qd_project SET name=?,department_id=?,revision=revision+1,updated_at=?
                           WHERE id=?""", name, department, now(), identifier)
        except IntegrityError as exc:
            if creating and one(for_update("SELECT id FROM qd_project WHERE code=?"), code):
                raise Problem(409, "项目编号已存在", "PROJECT_CODE_EXISTS") from exc
            raise Problem(409, "该部门已存在同名项目", "PROJECT_NAME_EXISTS") from exc
        audit(g.user["id"], "CREATE_PROJECT" if creating else "UPDATE_PROJECT", identifier)
        if creating or old["department_id"] != department:
            _audit_move("PROJECT", identifier, None if creating else old["department_id"], department)
        result = one(f"SELECT {PROJECT_FIELDS} FROM qd_project p WHERE p.id=?", identifier)
    return camel(result), 201 if creating else 200


@bp.post("/projects/<identifier>/delete")
def delete_project(identifier):
    with _admin_write():
        data = _project_body()
        if set(data) != {"revision"}:
            raise Problem(400, "删除项目仅需提供项目修订号")
        _lock_project(identifier, data["revision"])
        if one(for_update(REQUIREMENTS + " AND project_id=? LIMIT 1"), identifier):
            raise Problem(409, "该项目下存在需求，无法删除", "PROJECT_HAS_REQUIREMENTS")
        if execute("DELETE FROM qd_project_scope WHERE project_id=?", identifier) != 1:
            raise Problem(404, NOT_FOUND)
        execute("UPDATE qd_project SET revision=revision+1,updated_at=? WHERE id=?", now(), identifier)
        audit(g.user["id"], "DELETE_PROJECT", identifier)
    return {"id": identifier, "deleted": True, "message": "项目已删除"}


@bp.put("/workitems/<identifier>/department")
def assign_department(identifier):
    with _admin_write():
        data = json_body()
        if "departmentId" not in data or set(data) - {"departmentId","departmentRevision","confirmPublic"}:
            raise Problem(400, "请明确指定归属部门或解除绑定")
        target = None if data["departmentId"] is None else _department_id(data["departmentId"])
        old = one(for_update("""SELECT id,department_id,department_revision FROM qd_workitem
            WHERE id=? AND category IN ('Req','Task','Bug')"""), identifier)
        if not old or old["id"] != identifier:
            raise Problem(404, NOT_FOUND)
        if type(data.get("departmentRevision")) is not int or data["departmentRevision"] != old["department_revision"]:
            raise Problem(409, "工作项归属已变化，请刷新后重试")
        if old["department_id"] != target:
            if target is None and data.get("confirmPublic") is not True:
                raise Problem(409, "解除部门绑定后，所有登录用户都能看到这条记录", "PUBLIC_CONFIRM_REQUIRED")
            execute("UPDATE qd_workitem SET department_id=?,department_revision=department_revision+1 WHERE id=?",
                    target, identifier)
            _audit_move("WORKITEM", identifier, old["department_id"], target)
        result = one("SELECT w.id," + ITEM_DEPARTMENT + " FROM qd_workitem w WHERE w.id=?", identifier)
    return camel(result)


@query_route(bp, "/projects/options", f"departmentId scope {PAGE}")
def project_options():
    where, args = _directory_scope()
    scope = DIRECTORY + where
    selection = query_params.get("scope", "business")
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


def _workitem_access(args):
    if not g.active_department:
        return "w.department_id IS NULL"
    args.append(g.active_department)
    return "(w.department_id IS NULL OR w.department_id=?)"


def _checked_scope(project_id, *, lock=False):
    args = []
    where = _workitem_access(args)
    if project_id:
        directory, params = _directory_scope()
        sql = "SELECT p.id" + DIRECTORY + directory + " AND s.business_visible=TRUE AND p.id=?"
        if lock and is_mysql():
            sql += " FOR SHARE"
        choice = one(sql, *params, project_id)
        if not choice or choice["id"] != project_id:
            raise Problem(404, NOT_FOUND)
        where += " AND w.project_id=?"
        args.append(project_id)
    return where, args


def _project_visible(project_id):
    # A public work item does not grant access to its source project.
    if not hasattr(g, "source_projects"):
        where, args = _directory_scope()
        g.source_projects = {row["id"] for row in rows(
            "SELECT p.id" + DIRECTORY + where + " AND s.business_visible=TRUE", *args)}
    return project_id in g.source_projects


# Only qd_relation joins can verify both ends of a relation. Never replay links
# or counts embedded in historical snapshots, including native:* field aliases.
_RELATION_KEY = re.compile(
    r"parent|child|sub(?:task|item|workitem|requirement|bug)|related|relation|association|associated|"
    r"(?:workitem|item|task|requirement|bug|unavailable)(?:relation|link|parent|child)|"
    r"(?:linked|target|source)(?:workitem|item|task|requirement|bug)|"
    r"links?$|dependencies$|predecessor|successor|(?:workitems|tasks|bugs|requirements)$"
)
_PROJECT_KEY = re.compile(r"project|space|source(?:id|url|requirementurl)|organizationid")


def _hidden_key(key, show_project):
    name = re.sub(r"[_\-\s]", "", key.rsplit(":", 1)[-1].lower())
    return _RELATION_KEY.match(name) or (not show_project and _PROJECT_KEY.match(name))


def _hidden_descriptor(entry, show_project):
    # Some custom fields carry the identifying key next to a generic "value".
    if not isinstance(entry, dict):
        return False
    aliases = ("fieldIdentifier", "fieldKey", "fieldId", "fieldName", "key")
    return any(isinstance(entry.get(k), str) and _hidden_key(entry[k], show_project) for k in aliases)


def _safe_fields(value, show_project):
    if isinstance(value, list):
        return [_safe_fields(entry, show_project) for entry in value if not _hidden_descriptor(entry, show_project)]
    if isinstance(value, dict):
        return {key: _safe_fields(entry, show_project) for key, entry in value.items()
                if not _hidden_key(key, show_project) and not _hidden_descriptor(entry, show_project)}
    return value


def _item_fields(item):
    show_project = _project_visible(item["projectId"])
    if not show_project:
        item.pop("projectId")
        item.pop("sourceId")
    return item


def _visible_profiles(project_id):
    where, args = _checked_scope(project_id)
    profiles = requirement_profiles(f"""EXISTS (SELECT 1 FROM qd_workitem w WHERE w.project_id=p.id
        AND w.category='Req' AND COALESCE(w.workitem_type_id,'')=f.workitem_type_id AND {where})""", args)
    return {key: _safe_fields(fields, _project_visible(key[0])) for key, fields in profiles.items()}


def _view():
    value = query_params.get("view") or "all"
    if value not in ("all", "follow"):
        raise Problem(400, "需求视图只能为 all 或 follow")
    return value


def _list_items(category, project_id, columns):
    where, args = _checked_scope(project_id)
    scope = " FROM qd_workitem w JOIN qd_project p ON p.id=w.project_id WHERE w.category=? AND " + where
    args.insert(0, category)
    options = rows("SELECT DISTINCT w.source_status" + scope +
                   " AND TRIM(w.source_status)<>'' ORDER BY w.source_status", *args)
    selected = statuses(query_params.getlist("status"))
    if selected:
        marks = ",".join("?" for _ in selected)
        scope += f" AND w.source_status IN ({marks})"
        args.extend(selected)
    keyword = query_params.get("q", "").strip()
    if keyword:
        scope += (" AND (INSTR(LOWER(w.subject),LOWER(?))>0"
                  " OR INSTR(LOWER(COALESCE(NULLIF(w.serial_number,''),w.external_id)),LOWER(?))>0)")
        args.extend([keyword, keyword])
    if category == "Req":
        fields = (*TEXT_FILTERS, "plannedFinishFrom", "plannedFinishTo")
        filters = validate_filters({key: query_params[key] for key in fields if key in query_params})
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


@query_route(bp, "/defects", f"departmentId projectId q status {PAGE}", multi_status=True)
def defects():
    result = _list_items("Bug", query_params.get("projectId", "").strip(), SUMMARY_COLUMNS)
    result["items"] = [_item_fields(item) for item in result["items"]]
    return result


def _versions(raw, extra):
    snapshot = (raw or "").strip()
    versions = json.loads(snapshot).get("versions") if snapshot else None
    return _safe_fields(versions if versions is not None else extra.get("native:versions"), False)


@query_route(bp, "/requirements",
             f"departmentId projectId q status view summary includeVersions {PAGE} "
             "title frontendDeveloper backendDeveloper owner testOwner plannedFinishFrom plannedFinishTo",
             multi_status=True)
def requirements():
    project_id = query_params.get("projectId", "").strip()
    view = _view()
    include_versions = query_params.get("includeVersions", "").lower() == "true"
    if query_params.get("summary", "").lower() == "true":
        # The portal has a fixed layout, independent of personal column settings.
        select = WORKBENCH_COLUMNS + (",w.raw_fields_json,w.extra_fields_json" if include_versions else "")
        result = _list_items("Req", project_id, select)
        if include_versions:
            for item in result["items"]:
                extra = json.loads(item.pop("extraFieldsJson") or "{}")
                item["versions"] = _versions(item.pop("rawFieldsJson"), extra)
        return result

    profiles = _visible_profiles(project_id)
    columns = user_columns(g.user["id"], project_id, view, profiles)
    visible = {column["key"] for column in columns if column["visible"]}
    select = DETAIL_COLUMNS if include_versions else REQUIREMENT_COLUMNS
    result = _list_items("Req", project_id, select)
    for item in result["items"]:
        fields = profiles.get((item["projectId"], item["workitemTypeId"] or ""), [])
        _item_fields(item)
        extra = _safe_fields(json.loads(item.pop("extraFieldsJson") or "{}"), "projectId" in item)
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
    project_id = query_params.get("projectId", "").strip()
    view = _view()
    body = json_body()
    if "visibleKeys" not in body:
        raise Problem(400, "请提供 visibleKeys 展示列")
    keys = body["visibleKeys"]
    args = (g.user["id"], project_id, view)
    with transaction():
        _checked_scope(project_id, lock=True)
        if keys is None:
            execute("DELETE FROM qd_requirement_list_preference WHERE user_id=? AND project_scope=? AND view_key=?", *args)
        else:
            validate_columns(keys, _visible_profiles(project_id))
            update = ("ON DUPLICATE KEY UPDATE visible_keys_json=?" if is_mysql() else
                      "ON CONFLICT(user_id,project_scope,view_key) DO UPDATE SET visible_keys_json=?")
            stored = json.dumps(keys, ensure_ascii=False)
            execute("INSERT INTO qd_requirement_list_preference(user_id,project_scope,view_key,visible_keys_json) "
                    "VALUES(?,?,?,?) " + update, *args, stored, stored)
    return {"message": "已保存列设置"}


@query_route(bp, "/requirements/follow-query", "departmentId projectId")
def follow_query():
    project_id = query_params.get("projectId", "").strip()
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
    project_id = query_params.get("projectId", "").strip()
    user = g.user["id"]
    with transaction():
        _checked_scope(project_id, lock=True)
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
    item = _item_fields(camel(record))
    snapshot = (item.pop("rawFieldsJson") or "").strip()
    item.pop("extraFieldsJson")
    item["relationsStale"] = bool(item["relationsStale"])
    item["rawFieldsAvailable"] = bool(snapshot)
    item["rawFields"] = _safe_fields(json.loads(snapshot), "projectId" in item) if snapshot else {}
    return item


def _detail(item_id, categories):
    args = [item_id, *categories]
    marks = ",".join("?" for _ in categories)
    scope = _workitem_access(args)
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


@query_route(bp, "/requirements/<item_id>", "departmentId")
def requirement_detail(item_id):
    record = _detail(item_id, ("Req",))
    item = _detail_fields(record)
    profile_key = (record["project_id"], record["workitem_type_id"] or "")
    profiles = requirement_profiles("p.id=? AND f.workitem_type_id=?", profile_key)
    fields = _safe_fields(profiles.get(profile_key, []), "projectId" in item)
    extra = _safe_fields(json.loads(record["extra_fields_json"] or "{}"), "projectId" in item)
    item["extraFields"] = {field["key"]: extra[field["key"]] for field in fields if field["key"] in extra}
    item["extraColumns"] = extra_columns(fields)
    args = [item_id]
    scope = _workitem_access(args)
    related = rows(
        f"SELECT {DETAIL_COLUMNS},r.relation_type FROM qd_relation r "
        "JOIN qd_workitem w ON w.id=r.target_id JOIN qd_project p ON p.id=w.project_id "
        "WHERE r.requirement_id=? AND " + scope + " ORDER BY w.category,w.serial_number,w.id,r.relation_type", *args,
    )
    item["related"] = _group_relations(_detail_fields(row) for row in related)
    item["sourceRequirementUrl"] = _requirement_url(record) if "projectId" in item else ""
    # Unresolved references have no local item against which we can check a department.
    item["hasUnavailableRelations"] = bool(one(
        "SELECT 1 FROM qd_unavailable_relation WHERE requirement_id=? LIMIT 1", item_id))
    item["unavailableRelations"] = []
    return item


def _related_requirements(item_id, categories):
    item = _detail_fields(_detail(item_id, categories))
    args = [item_id]
    scope = _workitem_access(args)
    related = rows(
        f"SELECT {SUMMARY_COLUMNS},r.relation_type FROM qd_relation r "
        "JOIN qd_workitem w ON w.id=r.requirement_id JOIN qd_project p ON p.id=w.project_id "
        "WHERE r.target_id=? AND w.category='Req' AND " + scope + " ORDER BY w.serial_number,w.id,r.relation_type", *args,
    )
    item["requirements"] = _group_relations(_item_fields(camel(row)) for row in related)
    return item


@query_route(bp, "/defects/<item_id>", "departmentId")
def defect_detail(item_id):
    return _related_requirements(item_id, ("Bug",))


@query_route(bp, "/workitems/<item_id>", "departmentId")
def workitem_detail(item_id):
    return _related_requirements(item_id, ("Task", "Bug"))
