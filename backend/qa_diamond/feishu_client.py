"""Feishu API adapter. Never expose upstream bodies, secrets or access tokens."""

import json
import re
from uuid import uuid4

import requests
from flask import current_app

from .db import Problem


IDENTIFIER = re.compile(r"[A-Za-z0-9_-]{1,128}")
KEY_FIELD = "平台需求ID"


def _request(url, failure, *, token=None, body=None, params=None):
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    try:
        with requests.request(
            "GET" if body is None else "POST", url, headers=headers, json=body, params=params,
            timeout=(8, 15), allow_redirects=False, stream=True,
        ) as response:
            if response.status_code == 429:
                raise Problem(502, "飞书请求达到频率限制，请稍后重试")
            if response.status_code >= 500:
                raise Problem(502, "飞书服务暂时不可用，请稍后重试")
            if not 200 <= response.status_code < 300:
                raise Problem(502, "飞书" + failure)
            content = bytearray()
            for chunk in response.iter_content(65536):
                content.extend(chunk)
                if len(content) > 16_000_000:
                    raise Problem(502, "飞书单页响应过大")
            payload = json.loads(content)
    except (requests.RequestException, ValueError):
        raise Problem(502, "飞书连接失败或响应无效，请检查服务网络") from None
    if not isinstance(payload, dict) or type(payload.get("code")) is not int:
        raise Problem(502, "飞书返回的响应格式不符合预期")
    if payload["code"] != 0:
        raise Problem(502, f"飞书{failure}（错误码 {payload['code']}）")
    if token is None:
        return payload
    if not isinstance(payload.get("data"), dict):
        raise Problem(502, "飞书响应缺少业务数据，请核对本次操作结果")
    return payload["data"]


def access_token(app_id, secret):
    endpoint = current_app.config.get("FEISHU_AUTH_ENDPOINT", "https://accounts.feishu.cn/oauth/v3/token")
    response = _request(endpoint, "应用认证失败，请检查应用标识、密钥及发布状态", body={
        "grant_type": "client_credentials", "client_id": app_id, "client_secret": secret,
    })
    token = response.get("access_token")
    if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9._~+/=-]+", token):
        raise Problem(502, "飞书未返回有效的应用访问令牌")
    return token


def _text(item, key):
    value = item.get(key) if isinstance(item, dict) else None
    if not isinstance(value, str) or not value.strip():
        raise Problem(502, f"飞书返回的 {key} 缺失或无效")
    return value


def _record_key(value):
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if not isinstance(value, list) or not all(
        isinstance(part, dict) and isinstance(part.get("text"), str) for part in value
    ):
        raise Problem(409, "飞书平台需求 ID 存在无法识别的文本内容")
    return "".join(part["text"] for part in value).strip()


def _field(item):
    _text(item, "field_id")
    _text(item, "field_name")
    if type(item.get("type")) is not int:
        raise Problem(502, "飞书字段缺少类型")
    return item


class FeishuTable:
    def __init__(self, token, document, table):
        if not IDENTIFIER.fullmatch(document) or not IDENTIFIER.fullmatch(table):
            raise Problem(400, "表格或数据表标识格式无效")
        base = current_app.config.get("FEISHU_API_ENDPOINT", "https://open.feishu.cn").rstrip("/")
        self.token = token
        self.table = table
        self.url = f"{base}/open-apis/bitable/v1/apps/{document}/tables/{table}"
        self.sheet = f"{base}/open-apis/sheets/v3/spreadsheets/{document}/sheets/{table}"

    def verify(self, table_type):
        failure = "无法读取指定表格，请检查表格标识、应用读取权限及文档授权"
        if table_type == "SHEET":
            sheet = _request(self.sheet, failure, token=self.token).get("sheet")
            valid = isinstance(sheet, dict) and sheet.get("sheet_id") == self.table
        else:
            data = _request(self.url + "/fields", failure, token=self.token, params={"page_size": 1})
            valid = isinstance(data.get("items"), list)
        if not valid:
            raise Problem(502, "飞书返回的表格信息不符合预期")

    def _pages(self, path, size, body=None):
        seen = set()
        received, total = 0, None
        params = {"page_size": size}
        while True:
            page = _request(self.url + path, "读取多维表格分页失败", token=self.token, params=params.copy(), body=body)
            items, more, count = page.get("items"), page.get("has_more"), page.get("total")
            if not isinstance(more, bool):
                raise Problem(502, "飞书分页缺少结束标记")
            if count is not None:
                if type(count) is not int or count < 0 or (total is not None and count != total):
                    raise Problem(502, "飞书分页总数无效或读取期间发生变化")
                total = count
            if items is None and not more and total == received == 0:
                return
            if not isinstance(items, list):
                raise Problem(502, "飞书分页未返回完整的记录列表")
            yield from items
            received += len(items)
            if not more:
                if total is not None and received != total:
                    raise Problem(502, "飞书分页记录与总数不一致")
                return
            cursor = _text(page, "page_token")
            if not items or (total is not None and received >= total) or cursor in seen:
                raise Problem(502, "飞书分页未向前推进，请重新获取")
            seen.add(cursor)
            params["page_token"] = cursor

    def fields(self):
        fields, ids = {}, set()
        for item in self._pages("/fields", 100):
            field = _field(item)
            if field["field_id"] in ids or field["field_name"] in fields:
                raise Problem(502, "飞书字段目录包含重复字段")
            ids.add(field["field_id"])
            fields[field["field_name"]] = field
        return fields

    def create_field(self, name, kind):
        data = _request(self.url + "/fields", "新增字段失败", token=self.token,
                        body={"field_name": name, "type": kind})
        created = _field(data.get("field"))
        if created["type"] != kind or created["field_name"] != name:
            raise Problem(502, "飞书创建的字段与请求不一致")
        return created

    def record_ids(self):
        records, ids = {}, set()
        for item in self._pages("/records/search", 500, {"field_names": [KEY_FIELD]}):
            record_id = _text(item, "record_id")
            if record_id in ids:
                raise Problem(502, "飞书记录分页出现重复记录，请重新获取")
            ids.add(record_id)
            if not isinstance(item.get("fields"), dict):
                raise Problem(502, "飞书记录未返回字段对象")
            key = _record_key(item["fields"].get(KEY_FIELD))
            if key:
                if key in records:
                    raise Problem(409, "飞书表存在重复的平台需求 ID，请处理后重试")
                records[key] = record_id
        return records

    def write_records(self, records, *, update):
        if not 1 <= len(records) <= 1000:
            raise Problem(400, "飞书批量写入每次需包含 1 至 1000 条记录")
        operation = "batch_update" if update else "batch_create"
        params = None if update else {"client_token": str(uuid4())}
        data = _request(self.url + "/records/" + operation, "批量更新记录失败" if update else "批量新增记录失败",
                        token=self.token, params=params, body={"records": records})
        returned = data.get("records")
        if not isinstance(returned, list) or len(returned) != len(records):
            raise Problem(502, "飞书批量写入返回的记录数量与请求不符，请核对后重试")
        ids = {_text(item, "record_id") for item in returned}
        if len(ids) != len(records):
            raise Problem(502, "飞书批量写入返回了重复的记录标识")
        if update and ids != {record["record_id"] for record in records}:
            raise Problem(502, "飞书批量更新返回的记录标识与请求不符，请核对后重试")
