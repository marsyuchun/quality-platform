"""Read-only history for the retired synchronization jobs."""

import json

from flask import Blueprint, g, request

from .auth import project_clause
from .db import Problem, camel, one, paged


bp = Blueprint("runs", __name__)
PUBLIC_FIELDS = "r.id,r.job_id,r.batch_id,r.trigger_type,r.status,r.started_at,r.ended_at"
COUNTERS = ("read_count", "created_count", "updated_count", "unchanged_count", "failed_count")


def _page(columns, scope, order, args, *, page_key="page", default_size=20):
    try:
        page = int(request.args.get(page_key, 1))
        size = int(request.args.get("pageSize", default_size))
    except ValueError:
        raise Problem(400, "页码和每页数量必须为整数") from None
    result = paged(f"SELECT {columns}{scope} ORDER BY {order}", "SELECT COUNT(*)" + scope, args, page, size)
    result["items"] = [camel(row) for row in result["items"]]
    return result


def _run_access(args):
    if g.user["admin_flag"]:
        return "1=1"
    projects = project_clause("rp.project_id", args)
    return f"EXISTS (SELECT 1 FROM qd_run_project rp WHERE rp.run_id=r.id AND {projects})"


@bp.get("/runs")
def runs():
    if "jobId" not in request.args:
        raise Problem(400, "请提供 jobId")
    args = [request.args["jobId"]]
    scope = " FROM qd_run r WHERE r.job_id=? AND " + _run_access(args)
    status = request.args.get("status", "").strip()
    if status:
        scope += " AND r.status=?"
        args.append(status)
    columns = "r.*" if g.user["admin_flag"] else PUBLIC_FIELDS
    return _page(columns, scope, "r.started_at DESC,r.start_order DESC,r.id DESC", args)


def _checked_run(run_id, columns):
    args = [run_id]
    run = one(f"SELECT {columns} FROM qd_run r WHERE r.id=? AND " + _run_access(args), *args)
    if not run:
        raise Problem(404, "记录不存在或无权访问")
    return camel(run)


@bp.get("/runs/<run_id>")
def run_detail(run_id):
    admin = g.user["admin_flag"]
    run = _checked_run(run_id, "r.*" if admin else PUBLIC_FIELDS)
    args = [run_id]
    scope = " FROM qd_run_project WHERE run_id=? AND " + project_clause("project_id", args)
    projects = _page("*", scope, "project_name,id", args, page_key="projectPage")
    for project in projects["items"]:
        project["baseline"] = bool(project["baseline"])
    run["projects"] = projects
    if admin:
        run["configSnapshot"] = json.loads(run["configSnapshot"])
        run["scopeSnapshot"] = json.loads(run["scopeSnapshot"])
    else:
        # Compute totals over every authorized project, including those outside the current page.
        sums = ",".join(f"COALESCE(SUM({key}),0) AS {key}" for key in COUNTERS)
        totals = one(f"SELECT {sums},MAX(CASE WHEN status='CANCELLED' THEN 1 ELSE 0 END) AS stopped" + scope, *args)
        run.update(camel({key: int(totals[key]) for key in COUNTERS}))
        if run["status"] not in ("RUNNING", "QUEUED", "CANCELLING"):
            if totals["stopped"]:
                run["status"] = "CANCELLED"
            else:
                run["status"] = "PARTIAL_FAILED" if run["failedCount"] else "SUCCESS"
        run["message"] = "仅展示当前账号有权限的项目执行结果"
    return run


@bp.get("/runs/<run_id>/logs")
def run_logs(run_id):
    _checked_run(run_id, "r.id")
    args = [run_id]
    scope = " FROM qd_run_log WHERE run_id=? AND " + project_clause("project_id", args)
    return _page("id,project_id,logged_at,level_code,message", scope, "logged_at,log_order,id", args, default_size=50)
