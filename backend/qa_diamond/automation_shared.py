"""Shared access checks and persistence helpers for scoped automation requests."""
from contextlib import contextmanager
from functools import wraps
import json

from flask import g, has_request_context, request

from . import automation_validation as check
from .queries import is_read_request, query_params
from .db import (IntegrityError, Problem, audit, execute, for_update, is_mysql,
                 now, one, rows, transaction, uid)


NOT_FOUND = "记录不存在或无权访问"


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def payload():
    return check.request_body(request.get_data() if request.is_json else b"")


@contextmanager
def authenticated_write():
    with transaction():
        # Grants and sessions can change after authentication but before this transaction.
        user = one(for_update("SELECT enabled,auth_version,admin_flag FROM qd_user WHERE id=?"), g.user["id"])
        if (not user or not user["enabled"] or user["auth_version"] != g.user["auth_version"]
                or user["admin_flag"] != g.user["admin_flag"]):
            raise Problem(401, "账号权限发生变化，请重新登录")
        yield


def query_id(key):
    if len(query_params.getlist(key)) != 1:
        raise Problem(400, "请指定唯一的部门和业务线")
    return check.text(query_params[key], "范围 ID", 36)


def _scope_read(sql):
    # Locking reads avoid opening an InnoDB snapshot before acquiring the target row.
    if is_mysql() and (not has_request_context() or not is_read_request()):
        return sql + " FOR SHARE"
    return sql


def require_department(identifier):
    args = [identifier]
    sql = "SELECT id,name FROM qd_department WHERE id=?"
    if not g.user["admin_flag"]:
        args.append(g.user["id"])
        sql += " AND id IN (SELECT department_id FROM qd_user_department WHERE user_id=?)"
    dept = one(_scope_read(sql), *args)
    if not dept or dept["id"] != identifier:
        raise Problem(404, NOT_FOUND)
    return dept


def scoped(handler):
    """Every line-scoped endpoint reads exactly one authorised department and line."""
    @wraps(handler)
    def endpoint(**kwargs):
        writing = not is_read_request()
        data = payload() if writing else None
        with authenticated_write() if writing else transaction():
            department = require_department(query_id("departmentId"))
            line_id = query_id("businessLineId")
            line = one(_scope_read("SELECT * FROM qd_business_line WHERE id=? AND department_id=?"),
                       line_id, department["id"])
            if not line or line["id"] != line_id:
                raise Problem(404, NOT_FOUND)
            line["department_name"] = department["name"]
            if writing:
                if (data.get("departmentId", department["id"]) != department["id"]
                        or data.get("businessLineId", line_id) != line_id):
                    raise Problem(404, NOT_FOUND)
                kwargs["body"] = data
            return handler(line, **kwargs)
    return endpoint


def asset(table, identifier, line, lock=False):
    # Table names are endpoint constants. Include the scope in the locking read itself.
    sql = f"SELECT * FROM {table} WHERE id=? AND business_line_id=?"
    item = one(for_update(sql) if lock else sql, identifier, line["id"])
    if not item or item["id"] != identifier:
        raise Problem(404, NOT_FOUND)
    return item


def revision(record, body, key="revision"):
    value = body.get(key)
    if type(value) is not int or record["revision"] != value:
        raise Problem(409, "配置已变更，请刷新并重新确认后再操作")


def can_delete(row):
    return bool(g.user["admin_flag"] or row["created_by"] == g.user["id"])


def save_named(table, identifier, fields, label):
    """Update only fields from the handler, after it locked and checked the existing row."""
    create = identifier is None
    fields["name_key"] = fields["name"].casefold()
    if table in ("qd_api_environment", "qd_api_scene", "qd_api_case"):
        fields["updated_at"] = now()
        if create:
            fields["created_by"] = g.user["id"]
    try:
        if create:
            identifier = uid()
            fields.update(id=identifier, revision=1)
            marks = ",".join("?" for _ in fields)
            execute(f"INSERT INTO {table} ({','.join(fields)}) VALUES ({marks})", *fields.values())
        else:
            columns = ",".join(f"{column}=?" for column in fields)
            execute(f"UPDATE {table} SET {columns},revision=revision+1 WHERE id=?", *fields.values(), identifier)
    except IntegrityError as exc:
        raise Problem(409, f"同一范围内已存在同名{label}") from exc
    audit(g.user["id"], ("CREATE_" if create else "UPDATE_") + table[3:].upper(), identifier)
    return identifier


def page(columns, source, args, order, total=None):
    sql = "SELECT " + columns + source + " ORDER BY " + order
    number = max(1, query_params.get("page", 1, type=int))
    size = min(200, max(1, query_params.get("pageSize", 20, type=int)))
    # Reports already have per-result totals. Do not execute the same search a third time.
    if total is None:
        total = one("SELECT COUNT(*) AS n" + source, *args)["n"]
    offset = (number - 1) * size
    items = rows(sql + " LIMIT ? OFFSET ?", *args, size, offset) if offset < total else []
    return dict(items=items, page=number, pageSize=size, total=total)


def keyword(key="q", limit=500):
    value = query_params.get(key, "").strip()
    return check.text(value, "搜索条件", limit).casefold() if value else ""


def json_field(column, key):
    # The JSON paths and columns here are internal constants.
    sql = f"JSON_EXTRACT({column},'$.{key}')"
    return f"JSON_UNQUOTE({sql})" if is_mysql() else sql


def case_refs():
    """Expand the current scene (alias s) in the surrounding FROM clause."""
    if is_mysql():
        # JSON_TABLE and the application database may use different collations.
        table = "JSON_TABLE(s.case_ids_json, '$[*]' COLUMNS (case_id VARCHAR(36) PATH '$')) AS refs"
        return table, "CAST(refs.case_id AS BINARY)"
    return "json_each(s.case_ids_json) AS refs", "refs.value"


def environment(row, line):
    return dict(id=row["id"], name=row["name"], departmentId=line["department_id"],
                businessLineId=row["business_line_id"], baseUrl=row["base_url"], timeoutMs=row["timeout_ms"],
                variables=json.loads(row["variables_json"]), serviceConfigs=json.loads(row["service_configs_json"]),
                revision=row["revision"], canDelete=can_delete(row))


def environments(line):
    return [environment(row, line) for row in rows(
        "SELECT * FROM qd_api_environment WHERE business_line_id=? ORDER BY name,id", line["id"])]
