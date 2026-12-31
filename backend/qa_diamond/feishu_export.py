"""Build and validate a complete requirement snapshot before writing to a remote table."""

import hashlib
import json
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

from flask import g

from .db import Problem, camel, one, rows, transaction
from .feishu_client import KEY_FIELD
from .requirement_fields import BASE_COLUMNS, requirement_profiles


FIXED = tuple(column for column in BASE_COLUMNS if column[0] != "id")
FIELD_TYPES = {"NUMBER": 2, "DATE": 5, "DATETIME": 5, "TIMESTAMP": 5, "BOOLEAN": 7}
TYPE_LABELS = {1: "文本", 2: "数字", 5: "日期", 7: "复选框"}
ALIASES = {
    "需求名称": ("需求标题", "标题", "名称"), "需求描述": ("描述", "正文"), "状态": ("需求状态",),
    "负责人": ("需求负责人",), "所属项目": ("项目名称", "项目"), "需求编号": ("需求单号",), "更新时间": ("更新日期",),
}
SELECT_FIELDS = {"状态", "优先级", "需求类型", "所属项目", "负责人"}
PARTICIPANTS = {"测试负责人", "前端开发", "后端开发"}
DISPLAY_KEYS = ("displayValue", "displayName", "name", "label", "text", "value", "content")
HTML_TAGS = re.compile(r"</?(?:html|body|div|p|br|span|ul|ol|li|table|h[1-6]|img|a|b|i|em|strong|script|style|pre|code)\b", re.I)
SHANGHAI = ZoneInfo("Asia/Shanghai")
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


class _Description(HTMLParser):
    blocks = {"p", "div", "br", "hr", "ul", "ol", "li", "table", "tr", "pre", "h1", "h2", "h3", "h4", "h5", "h6"}
    ignored = {"head", "style", "script"}

    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)

    def handle_starttag(self, tag, attrs):
        if tag in self.ignored:
            self.hidden += 1
        self._newline(tag)

    def handle_endtag(self, tag):
        if tag in self.ignored and self.hidden:
            self.hidden -= 1
        self._newline(tag)

    def _newline(self, tag):
        if not self.hidden and tag in self.blocks and self.parts and not self.parts[-1].endswith("\n"):
            self.parts.append("\n")


def _display(value, keys):
    if value is None:
        return None
    if isinstance(value, dict):
        available = [key for key in keys if key in value]
        if not available and any(item is not None for item in value.values()):
            raise ValueError
        for key in available:
            text = _display(value[key], keys)
            if text:
                return text
        return None
    if isinstance(value, list):
        return "、".join(filter(None, (_display(item, keys) for item in value))) or None
    text = str(value).lower() if isinstance(value, bool) else str(value)
    return text if text.strip() else None


def _epoch(text):
    if text == "0":
        return None
    if re.fullmatch("[0-9]{10,13}", text):
        return int(text) * (1000 if len(text) == 10 else 1)
    normalized = text.replace("/", "-").replace(" ", "T")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}.*)?", normalized):
        raise ValueError
    date = datetime.fromisoformat(normalized)
    if date.tzinfo is None:
        date = date.replace(tzinfo=SHANGHAI)
    return (date - EPOCH) // timedelta(milliseconds=1)


def _value(item_id, label, kind, value, *, stored=False):
    # camel() already converted DATETIME to the millisecond values expected by Feishu.
    if stored and kind == "TIMESTAMP" and type(value) is int:
        return value or None
    keys = DISPLAY_KEYS if kind in ("USER", "MULTI_USER", "DESCRIPTION") else DISPLAY_KEYS + ("identifier", "id")
    try:
        text = _display(value, keys)
        if text is None:
            return None
        if kind == "DESCRIPTION" and HTML_TAGS.search(text):
            parser = _Description()
            parser.feed(text)
            parser.close()
            text = "".join(parser.parts).strip()
        if kind == "NUMBER":
            number = Decimal(text.strip())
            if not number.is_finite() or "_" in text:
                raise ValueError
            if number == number.to_integral_value() and number.adjusted() < 4300:
                return int(number)
            numeric = float(number)
            if Decimal(str(numeric)) != number:
                raise ValueError
            return numeric
        if FIELD_TYPES.get(kind) == 5:
            return _epoch(text.strip())
        if kind == "BOOLEAN":
            return {"true": True, "1": True, "是": True, "false": False, "0": False, "否": False}[text.strip().lower()]
        if len(text.encode()) > 100_000:
            raise Problem(422, f"需求 {item_id} 的「{label}」超过单元格 100,000 字节上限")
        return text or None
    except (ValueError, KeyError, InvalidOperation, OverflowError):
        raise Problem(422, f"需求 {item_id} 的「{label}」包含无法转换的字段值") from None


def _columns(profiles, project_id):
    columns = {KEY_FIELD: 1}
    columns.update((label, FIELD_TYPES.get(kind, 1)) for _, label, kind in FIXED)
    columns.update({"需求类型": 1, "需求描述": 1})
    sources, identities = {}, defaultdict(set)
    # A single project's column names must stay identical to those of an all-project export.
    for scope, fields in profiles.items():
        selected = []
        for field in fields:
            key, label, kind = field.get("key"), field.get("label"), field.get("dataType") or "TEXT"
            if kind == "ATTACHMENT" or key == "native:description":
                continue
            if not all(isinstance(part, str) and part.strip() for part in (key, label, kind)):
                raise Problem(422, "需求扩展字段缺少名称或标识")
            source = (key, label.strip(), kind)
            identities[label.strip().lower()].add(source)
            selected.append(source)
        if not project_id or scope[0] == project_id:
            sources[scope] = list(dict.fromkeys(selected))

    labels = {}
    reserved = {name.lower() for name in columns}
    used = reserved.copy()
    for fields in sources.values():
        for source in fields:
            if source in labels:
                continue
            key, label, kind = source
            if label.lower() in reserved or len(identities[label.lower()]) > 1:
                # Match the first eight characters of Java UUID.nameUUIDFromBytes for existing tables.
                identity = "\0".join((key, kind, label)).encode()
                label += "（" + hashlib.md5(identity, usedforsecurity=False).hexdigest()[:8] + "）"
            if label.lower() in used:
                raise Problem(422, "需求导出列名仍有冲突，请核对字段配置：" + label)
            used.add(label.lower())
            labels[source] = label
            columns[label] = FIELD_TYPES.get(kind, 1)
    return columns, {
        scope: [(source[0], labels[source], source[2]) for source in fields] for scope, fields in sources.items()
    }


def _row(item, sources):
    identifier = item["id"]
    if not (item.get("serialNumber") or "").strip():
        item["serialNumber"] = item.get("externalId")
    values = {KEY_FIELD: identifier}
    for key, label, kind in FIXED:
        values[label] = _value(identifier, label, kind, item.get(key), stored=True)
    detail = json.loads((item.get("rawFieldsJson") or "").strip() or "{}")
    extra = json.loads((item.get("extraFieldsJson") or "").strip() or "{}")
    work_type = detail.get("workitemType")
    name = None
    if isinstance(work_type, dict):
        name = work_type.get("name")
        if name is None:
            name = work_type.get("displayName")
    values["需求类型"] = _value(identifier, "需求类型", "TEXT", name) if isinstance(name, str) else None
    description = detail.get("description")
    if description is None:
        description = extra.get("native:description")
    values["需求描述"] = _value(identifier, "需求描述", "DESCRIPTION", description)
    scope = (item["projectId"], item["workitemTypeId"] or "")
    for key, label, kind in sources.get(scope, ()):
        values[label] = _value(identifier, label, kind, extra.get(key))
    return values


def _export_scope(project_id=""):
    # Explicit admin-only export keeps the approved directory independent from portal read access.
    if not g.user["admin_flag"]:
        return "1=0", []
    where = "EXISTS (SELECT 1 FROM qd_project_scope s WHERE s.project_id=p.id AND s.business_visible=TRUE)"
    return (where + " AND p.id=?", [project_id]) if project_id else (where, [])


def snapshot(project_id):
    with transaction():
        profiles = requirement_profiles(*_export_scope())
        where, args = _export_scope(project_id)
        if project_id and not one("SELECT id FROM qd_project p WHERE " + where, *args):
            raise Problem(404, "记录不存在或无权访问")
        columns, sources = _columns(profiles, project_id)
        sql = """
            SELECT w.*, p.name AS project_name FROM qd_workitem w JOIN qd_project p ON p.id=w.project_id
            WHERE w.category='Req' AND
        """ + where
        result = []
        while True:
            after = " AND w.id>?" if result else ""
            params = [*args, result[-1][KEY_FIELD]] if result else args
            page = rows(sql + after + " ORDER BY w.id LIMIT 200", *params)
            result.extend(_row(camel(record), sources) for record in page)
            if len(page) < 200:
                return columns, result


def match_columns(columns, remote):
    plan, used = {}, set()
    for name, kind in columns.items():
        target = name
        if name not in remote:
            aliases = [alias for alias in ALIASES.get(name, ()) if alias not in columns and alias in remote]
            if len(aliases) > 1:
                raise Problem(409, f"飞书字段「{name}」有多个候选列，请保留一个同名列")
            if aliases:
                target = aliases[0]
        # Names cannot identify Feishu accounts. Keep native participant fields intact.
        if kind == 1 and name in PARTICIPANTS:
            alternate = name + "（文本）"
            native_person = target in remote and remote[target]["type"] == 11
            if native_person or (target not in remote and alternate in remote):
                if alternate in columns:
                    raise Problem(409, f"需求导出字段「{alternate}」与人员文本列重名")
                target = alternate
        if target in remote:
            field = remote[target]
            compatible = field["type"] == kind and (kind != 1 or field.get("ui_type", "") in ("", "Text"))
            if not compatible and not (kind == 1 and field["type"] == 3 and name in SELECT_FIELDS):
                raise Problem(409, f"飞书字段「{target}」的类型不兼容，需要{TYPE_LABELS[kind]}列")
        if target in used:
            raise Problem(409, f"飞书字段「{target}」匹配到多个需求字段")
        used.add(target)
        plan[name] = target
    return plan
