"""Department-scoped automation catalog and environment/service management."""
from flask import Blueprint, current_app, g

from . import automation_cases, automation_executions, automation_scenes, automation_validation as check
from .automation_shared import (NOT_FOUND, asset, authenticated_write, can_delete, case_refs,
                                encode, environment, environments, keyword, page, payload,
                                query_id, require_department, revision, save_named, scoped)
from .queries import AUTOMATION_SCOPE, PAGE, query_params, query_route
from .db import Problem, audit, execute, for_update, now, one, rows, transaction


bp = Blueprint("automation", __name__)
for module in (automation_cases, automation_scenes, automation_executions):
    bp.register_blueprint(module.bp)


@bp.before_request
def require_schema():
    if current_app.config["SCHEMA_VERSION"] not in ("24", "25", "26", "27"):
        raise Problem(503, "自动化功能需要数据库 V24，请联系管理员完成升级。", "SCHEMA_UPGRADE_REQUIRED")


def _line(row):
    return dict(id=row["id"], name=row["name"], departmentId=row["department_id"], revision=row["revision"])


@query_route(bp, "/automation/catalog", AUTOMATION_SCOPE)
def catalog():
    with transaction():
        department = require_department(query_id("departmentId"))
        lines = rows("SELECT * FROM qd_business_line WHERE department_id=? ORDER BY name,id", department["id"])
        envs = []
        if "businessLineId" in query_params:
            identifier = query_id("businessLineId")
            line = next((item for item in lines if item["id"] == identifier), None)
            if not line:
                raise Problem(404, NOT_FOUND)
            envs = environments(line)
        return dict(businessLines=[_line(item) for item in lines], environments=envs)


@bp.post("/automation/business-lines")
@bp.put("/automation/business-lines/<identifier>")
def save_line(identifier=None):
    body = payload()
    fields = dict(name=check.text(body.get("name"), "业务线名称", 60))
    with authenticated_write():
        if identifier:
            line = one(for_update("SELECT * FROM qd_business_line WHERE id=?"), identifier)
            if not line or line["id"] != identifier:
                raise Problem(404, NOT_FOUND)
            dept_id = line["department_id"]
            require_department(dept_id)
            if body.get("departmentId", dept_id) != dept_id:
                raise Problem(400, "不能变更已有业务线的所属部门")
            revision(line, body)
        else:
            dept_id = check.text(body.get("departmentId"), "部门", 36)
            fields["department_id"] = require_department(dept_id)["id"]
        if query_params.get("departmentId", dept_id) != dept_id:
            raise Problem(404, NOT_FOUND)
        identifier = save_named("qd_business_line", identifier, fields, "业务线")
        return _line(one("SELECT * FROM qd_business_line WHERE id=?", identifier))


@bp.post("/automation/environments")
@bp.put("/automation/environments/<identifier>")
@scoped
def save_environment(line, body, identifier=None):
    if "serviceConfigs" in body:
        raise Problem(400, "请通过服务环境配置单独保存服务参数")
    fields = dict(name=check.text(body.get("name"), "环境名称", 40), base_url=check.base_url(body.get("baseUrl")),
                  variables_json=encode(check.variables(body.get("variables"))),
                  timeout_ms=check.number(body.get("timeoutMs"), "请求超时（毫秒）", 1000, 60000))
    if identifier:
        revision(asset("qd_api_environment", identifier, line, lock=True), body)
    else:
        fields.update(business_line_id=line["id"], service_configs_json="{}")
    identifier = save_named("qd_api_environment", identifier, fields, "环境")
    return environment(asset("qd_api_environment", identifier, line), line)


@bp.put("/automation/environments/<identifier>/services/<service_id>")
@scoped
def configure_service(line, body, identifier, service_id):
    record = asset("qd_api_environment", identifier, line, lock=True)
    asset("qd_business_service", service_id, line)
    revision(record, body)
    config = dict(variables=check.variables(body.get("variables")))
    base = body.get("baseUrl")
    if base not in (None, ""):
        config["baseUrl"] = check.base_url(base)
    entries = environment(record, line)["serviceConfigs"]
    previous = entries.get(service_id, {})
    if config.get("baseUrl") or config["variables"]:
        entries[service_id] = config
    else:
        entries.pop(service_id, None)
    execute("UPDATE qd_api_environment SET service_configs_json=?,revision=revision+1,updated_at=? WHERE id=?",
            encode(entries), now(), identifier)
    changes = [k for k in ("baseUrl", "variables") if previous.get(k) != entries.get(service_id, {}).get(k)]
    audit(g.user["id"], "UPDATE_SERVICE_CONFIG", ":".join([identifier, service_id, *changes]))
    return environment(asset("qd_api_environment", identifier, line), line)


@bp.delete("/automation/environments/<identifier>", defaults={"table": "qd_api_environment"})
@bp.delete("/automation/scenes/<identifier>", defaults={"table": "qd_api_scene"})
@scoped
def remove(line, body, identifier, table):
    record = asset(table, identifier, line, lock=True)
    if not can_delete(record):
        raise Problem(403, "仅创建者和管理员可以删除")
    revision(record, body)
    execute(f"DELETE FROM {table} WHERE id=?", identifier)
    audit(g.user["id"], "DELETE_" + table[3:].upper(), identifier)
    return {"deleted": True}


@query_route(bp, "/automation/services", f"{AUTOMATION_SCOPE} q {PAGE}")
@scoped
def services(line):
    args = [line["id"]]
    source = " FROM qd_business_service WHERE business_line_id=?"
    if query := keyword(limit=60):
        source += " AND INSTR(name_key,?)>0"
        args.append(query)
    result = page("id,name,revision", source, args, "name,id")
    items = {item["id"]: item for item in result["items"]}
    if not items:
        return result
    for item in items.values():
        item.update(caseCount=0, sceneCount=0)
    refs, ref_id = case_refs()
    marks = ",".join("?" for _ in items)
    for row in rows(f"""
        SELECT v.service_id,COUNT(DISTINCT c.id) AS cases_used,COUNT(DISTINCT a.scene_id) AS scenes_used
        FROM qd_api_case c JOIN qd_api_case_version v ON v.case_id=c.id AND v.version_no=c.active_version_no
        LEFT JOIN (SELECT s.id AS scene_id, {ref_id} AS ref_id FROM qd_api_scene s
                   CROSS JOIN {refs} WHERE s.business_line_id=?) a ON a.ref_id=c.id
        WHERE c.business_line_id=? AND v.stage='PUBLISHED' AND v.service_id IN ({marks}) GROUP BY v.service_id
    """, line["id"], line["id"], *items):
        items[row["service_id"]].update(caseCount=row["cases_used"], sceneCount=row["scenes_used"])
    return result


@bp.post("/automation/services")
@bp.put("/automation/services/<identifier>")
@scoped
def save_service(line, body, identifier=None):
    fields = dict(name=check.text(body.get("name"), "服务名称", 60))
    if identifier:
        revision(asset("qd_business_service", identifier, line, lock=True), body)
    else:
        fields["business_line_id"] = line["id"]
    identifier = save_named("qd_business_service", identifier, fields, "服务")
    return one("SELECT id,name,revision FROM qd_business_service WHERE id=?", identifier)
