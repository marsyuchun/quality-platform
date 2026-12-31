"""Check the wire format, including cases where parsed JSON alone would hide escaping."""
from unittest.mock import patch

import pymysql
import pytest

from test_automation import app, csrf, login


def test_utf8_json_across_response_paths(app):
    anonymous = app.test_client()
    denied = anonymous.get("/api/projects")
    assert denied.status_code == 401
    assert "请先登录".encode() in denied.data
    assert b"\\u8bf7" not in denied.data
    client = login(app, "admin")
    headers = csrf(client)
    departments = client.post("/api/departments/query", headers=headers, json={})
    assert "通用中台事业群".encode() in departments.data
    assert departments.mimetype == "application/json"
    # Backslashes and control characters must still round-trip as entered.
    name = '中文 "服务" 🌏\n字面量\\u4e2d'
    created = client.post("/api/projects", headers=headers, json={
        "departmentId": "platform", "code": "CN_TEXT", "name": name,
    })
    assert created.status_code == 201 and created.json["name"] == name
    result = client.post("/api/projects/query", headers=headers, json={"q": "中文"})
    assert result.status_code == 200 and result.json["items"][0]["name"] == name
    assert '中文 \\"服务\\" 🌏\\n字面量\\\\u4e2d' in result.data.decode("utf-8")
    assert "接口不存在".encode() in client.get("/api/not-a-route").data
    error = client.post("/api/agent-eval/agents/query", headers=headers, json={})
    assert error.status_code == 400 and error.json["request_id"]
    assert error.json["message"].encode() in error.data
    with patch("qa_diamond.sessions.execute", side_effect=pymysql.OperationalError(2013, "timeout")):
        renewal = client.get("/api/auth/me?summary=true")
    assert renewal.status_code == 503 and "暂时无法验证登录状态".encode() in renewal.data


def test_query_validation_precedes_filters(app):
    client = login(app, "admin")
    headers = csrf(client)
    path = "/api/projects/query"
    for body in ({"page": True}, {"page": -1}, {"page": "1"}, {"pageSize": 1.5},
                 {"unassigned": "false"}, {"q": ["查找"]}, {"departmentId": ["platform"]},
                 {"q": {"wrong": True}}, {"departmentId": "platform", "unassigned": True}):
        response = client.post(path, json=body, headers=headers)
        assert response.status_code == 400, body
    for data in ("", "null", "[]", '{"page":1,"page":2}', r'{"q":"\ud800"}', '{"q":NaN}'):
        response = client.post(path, data=data, content_type="application/json", headers=headers)
        assert response.status_code == 400, data
    assert client.post(path, data="{}", headers=headers).status_code == 400
    assert client.post(path + "?q=old", json={}, headers=headers).status_code == 400
    for invalid in ("", "    ", " project ", None, []):
        assert client.post("/api/requirements/query", json={"projectId": invalid}, headers=headers).status_code == 400
    assert client.post("/api/requirements/query", json={"status": ["正常", 1]}, headers=headers).status_code == 400
    assert client.post("/api/requirements/query", json={"status": [], "summary": True},
                       headers=headers).status_code == 200
    assert client.post("/api/runs/query", json={"jobId": "abc", "status": ["成功"]},
                       headers=headers).status_code == 400


@pytest.mark.parametrize("params", [{"page": 1, "cursor": "2"}, {"cursor": True}, {"cursor": "NaN"}])
def test_invalid_cursor_cannot_fall_back_to_page_one(app, params):
    client = login(app, "admin")
    response = client.post("/api/agent-eval/plans/query", json=params, headers=csrf(client))
    assert response.status_code == 400

