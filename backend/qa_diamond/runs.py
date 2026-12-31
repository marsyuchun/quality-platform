"""Read-only history for the retired synchronization jobs."""

import json

from flask import Blueprint

from .auth import admin
from .queries import PAGE, query_params, query_route
from .db import Problem, camel, one, paged


bp = Blueprint("runs", __name__)


@bp.before_request
def history_access():
    admin()


def _page(columns, scope, order, args, *, page_key="page", default_size=20):
    try:
        page = int(query_params.get(page_key, 1))
        size = int(query_params.get("pageSize", default_size))
    except ValueError:
        raise Problem(400, "页码和每页数量必须为整数") from None
    result = paged(f"SELECT {columns}{scope} ORDER BY {order}", "SELECT COUNT(*)" + scope, args, page, size)
    result["items"] = [camel(row) for row in result["items"]]
    return result


@query_route(bp, "/runs", f"jobId status {PAGE}")
def runs():
    if "jobId" not in query_params:
        raise Problem(400, "请提供 jobId")
    args = [query_params["jobId"]]
    scope = " FROM qd_run r WHERE r.job_id=?"
    status = query_params.get("status", "").strip()
    if status:
        scope += " AND r.status=?"
        args.append(status)
    columns = "r.*"
    return _page(columns, scope, "r.started_at DESC,r.start_order DESC,r.id DESC", args)


def _checked_run(run_id, columns):
    args = [run_id]
    run = one(f"SELECT {columns} FROM qd_run r WHERE r.id=?", *args)
    if not run:
        raise Problem(404, "记录不存在或无权访问")
    return camel(run)


@query_route(bp, "/runs/<run_id>", "projectPage pageSize")
def run_detail(run_id):
    run = _checked_run(run_id, "r.*")
    args = [run_id]
    scope = " FROM qd_run_project WHERE run_id=?"
    projects = _page("*", scope, "project_name,id", args, page_key="projectPage")
    for project in projects["items"]:
        project["baseline"] = bool(project["baseline"])
    run["projects"] = projects
    run["configSnapshot"] = json.loads(run["configSnapshot"])
    run["scopeSnapshot"] = json.loads(run["scopeSnapshot"])
    return run


@query_route(bp, "/runs/<run_id>/logs", PAGE)
def run_logs(run_id):
    _checked_run(run_id, "r.id")
    args = [run_id]
    scope = " FROM qd_run_log WHERE run_id=?"
    return _page("id,project_id,logged_at,level_code,message", scope, "logged_at,log_order,id", args, default_size=50)
