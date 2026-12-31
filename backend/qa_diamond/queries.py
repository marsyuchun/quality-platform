"""Read-only POST queries and their legacy GET counterparts share one view."""

import re

from flask import current_app, request
from werkzeug.datastructures import ImmutableMultiDict
from werkzeug.local import LocalProxy

from .automation_validation import request_body
from .db import Problem


PAGE = "page pageSize"
AUTOMATION_SCOPE = "departmentId businessLineId"
EVAL_SCOPE = "departmentId agentId"
EVAL_PAGE = f"{EVAL_SCOPE} cursor {PAGE}"
BATCH_FILTERS = f"{EVAL_PAGE} mode state planId versionNo versionRevisionId"
ASSET_FILTERS = f"{EVAL_SCOPE} cursor pageSize stage keyword"

_BOOLEAN = {"summary", "includeVersions", "unassigned", "includeDisabled", "effectiveOnly"}
_PAGE_NUMBER = {"page", "pageSize", "projectPage"}
_QUERY = "qa_diamond.query_params"


def query_route(bp, rule, fields="", *, multi_status=False):
    """Opt in explicitly. Only these POST routes read filters from a JSON object."""
    spec = frozenset(fields.split()), multi_status

    def register(view):
        if getattr(view, "query_spec", spec) != spec:
            raise ValueError(f"Query aliases for {view.__name__} must share their parameter schema")
        view.query_spec = spec
        bp.get(rule)(view)
        bp.post(rule + "/query")(view)
        return view

    return register


def is_read_request():
    # A URL ending in /query is not enough to mark a business write as a read.
    return request.method in ("GET", "HEAD") or _QUERY in request.environ


def _scalar(key, value):
    if key in _BOOLEAN:
        if type(value) is not bool:
            raise Problem(400, f"{key} 必须是布尔值")
        return "true" if value else "false"
    if key in _PAGE_NUMBER:
        if type(value) is not int or not 1 <= value <= 2_147_483_647:
            raise Problem(400, f"{key} 必须是有效的正整数")
        return str(value)
    if key == "cursor":
        if not re.fullmatch(r"[0-9]{1,10}", str(value)):
            raise Problem(400, "分页游标无效")
        return str(value)
    if key in ("from", "to"):
        if type(value) is not int:
            raise Problem(400, "时间筛选参数应为毫秒时间戳")
        return str(value)
    if not isinstance(value, str) or re.search(r"[\x00\ud800-\udfff]", value):
        raise Problem(400, f"{key} 必须是有效的字符串")
    if key in {"departmentId", "projectId", "businessLineId", "agentId"} and (
            not value or value != value.strip() or len(value) > 36):
        raise Problem(400, f"{key} 不是有效的范围标识")
    return value


def prepare_query():
    """After session and CSRF validation, before department and business-line checks."""
    if request.method != "POST":
        return
    view = current_app.view_functions.get(request.endpoint)
    spec = getattr(view, "query_spec", None)
    if spec is None:
        return
    if request.query_string:
        raise Problem(400, "查询条件请仅通过 JSON 请求体传递")
    if not request.is_json:
        raise Problem(400, "请使用 JSON 对象提交查询条件")
    if request.content_length and request.content_length > 6 * 1024 * 1024:
        raise Problem(413, "查询条件过大")
    fields, multi_status = spec
    body = request_body(request.get_data())
    if body.keys() - fields:
        raise Problem(400, "存在不支持的查询字段")
    if "page" in body and "cursor" in body:
        raise Problem(400, "页码与游标不能同时指定")
    pairs = []
    for key, value in body.items():
        if key == "status" and multi_status and isinstance(value, list):
            pairs.extend((key, _scalar(key, item)) for item in value)
        else:
            pairs.append((key, _scalar(key, value)))
    request.environ[_QUERY] = ImmutableMultiDict(pairs)


# Query views and scope checks use the same get/getlist/type semantics as URL filters.
# Writes still read their original URL scope, independently of their JSON payload.
query_params = LocalProxy(lambda: request.environ.get(_QUERY, request.args))
