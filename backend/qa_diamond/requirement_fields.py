"""Column preferences, historical field definitions and requirement filters."""

import json
from datetime import date

from .db import Problem, one, rows


BASE_COLUMNS = (
    ("serialNumber", "需求编号", "TEXT"),
    ("subject", "需求名称", "TEXT"),
    ("sourceStatus", "状态", "TEXT"),
    ("ownerName", "负责人", "USER"),
    ("priority", "优先级", "SINGLE_SELECT"),
    ("testSubmissionDate", "提测时间", "DATE"),
    ("plannedFinish", "计划完成时间", "DATE"),
    ("testOwner", "测试负责人", "MULTI_USER"),
    ("projectName", "所属项目", "TEXT"),
    ("sourceModified", "云效修改时间", "TIMESTAMP"),
    ("firstSyncedAt", "创建时间", "TIMESTAMP"),
    ("updatedAt", "更新时间", "TIMESTAMP"),
    ("relationsSyncedAt", "关联同步", "TIMESTAMP"),
    ("frontendDeveloper", "前端开发", "MULTI_USER"),
    ("backendDeveloper", "后端开发", "MULTI_USER"),
    ("syncedAt", "平台同步时间", "TIMESTAMP"),
    ("externalId", "云效唯一标识", "TEXT"),
    ("id", "平台需求标识", "TEXT"),
)
FIXED_KEYS = {"subject", "sourceStatus", "ownerName", "priority", "testSubmissionDate", "plannedFinish", "testOwner"}
FIXED_FIELD_LABELS = {"优先级", "提测时间", "计划完成时间", "测试负责人"}
TEXT_FILTERS = {
    "title": "subject", "frontendDeveloper": "frontend_developer", "backendDeveloper": "backend_developer",
    "owner": "owner_name", "testOwner": "test_owner",
}


def requirement_profiles(where, args):
    configs = rows(
        "SELECT f.project_id, f.workitem_type_id, f.fields_json FROM qd_requirement_field_config f "
        "JOIN qd_project p ON p.id=f.project_id WHERE " + where + " ORDER BY f.project_id,f.workitem_type_id",
        *args,
    )
    return {
        (record["project_id"], record["workitem_type_id"]): json.loads(record["fields_json"])["fields"]
        for record in configs
    }


def extra_columns(fields):
    definitions = {}
    for field in fields:
        key, label = field["key"], field["label"]
        definitions.setdefault(key, {"key": key, "label": label, "dataType": field["dataType"], "aliases": [label]})
    return list(definitions.values())


def catalog(profiles):
    columns = {
        key: {"key": key, "label": label, "dataType": kind, "fixed": key in FIXED_KEYS, "visible": key in FIXED_KEYS}
        for key, label, kind in BASE_COLUMNS
    }
    for fields in profiles.values():
        for field in fields:
            label = field["label"]
            if label in FIXED_FIELD_LABELS or label in ("前端开发", "后端开发"):
                continue
            if label in ("创建时间", "更新时间"):
                label = "云效" + label
            key = field["key"]
            columns.setdefault(key, {
                "key": key, "label": label, "dataType": field["dataType"], "fixed": False, "visible": False,
            })
    return columns


def user_columns(user_id, project, view, profiles):
    columns = catalog(profiles)
    saved = one(
        "SELECT visible_keys_json FROM qd_requirement_list_preference WHERE user_id=? AND project_scope=? AND view_key=?",
        user_id, project, view,
    )
    keys = json.loads(saved["visible_keys_json"]) if saved else []
    if not FIXED_KEYS.issubset(keys):
        return list(columns.values())
    selected = {}
    for key in keys:
        if key in columns:
            selected[key] = dict(columns[key], visible=True)
    return list(selected.values()) + [column for key, column in columns.items() if key not in selected]


def validate_columns(keys, profiles):
    if not isinstance(keys, list) or not all(isinstance(key, str) for key in keys):
        raise Problem(400, "展示列须为字段标识数组")
    if len(keys) != len(set(keys)) or not set(keys).issubset(catalog(profiles)):
        raise Problem(400, "展示列包含重复或不可用的字段，请刷新后重试")
    if not FIXED_KEYS.issubset(keys):
        raise Problem(400, "七个固定列必须全部展示")


def statuses(values):
    if not isinstance(values, list) or len(values) > 128:
        raise Problem(400, "需求状态须为数组，一次最多选择 128 个状态")
    if not all(isinstance(value, str) and len(value) <= 128 for value in values):
        raise Problem(400, "需求状态须为不超过 128 字的文本")
    return list(dict.fromkeys(value for value in values if value.strip()))


def validate_filters(values):
    if not isinstance(values, dict):
        raise Problem(400, "filters 须为查询条件对象或 null")
    result = {}
    limits = {key: 255 for key in TEXT_FILTERS}
    limits.update(title=1024, q=1024, plannedFinishFrom=10, plannedFinishTo=10)
    for key, value in values.items():
        if key == "status":
            selected = statuses(value)
            if selected:
                result[key] = selected
            continue
        if key not in limits:
            raise Problem(400, "包含不受支持的需求查询条件")
        if not isinstance(value, str) or len(value) > limits[key]:
            raise Problem(400, "查询条件须为有效长度的文本")
        if value.strip():
            result[key] = value.strip()
    start, end = result.get("plannedFinishFrom"), result.get("plannedFinishTo")
    for day in (start, end):
        if day:
            try:
                if date.fromisoformat(day).isoformat() != day:
                    raise ValueError
            except ValueError:
                raise Problem(400, "计划完成时间请填写有效的年月日（YYYY-MM-DD）") from None
    if start and end and start > end:
        raise Problem(400, "计划完成时间的开始日期不能晚于结束日期")
    return result
