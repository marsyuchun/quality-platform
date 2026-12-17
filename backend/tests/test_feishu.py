"""Offline tests for the Feishu connector, snapshots and asynchronous upserts."""

import base64
import json
from datetime import datetime
from uuid import UUID

import pytest
import requests
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from flask import g

from qa_diamond import create_app, feishu
from qa_diamond.db import Problem, execute, one, transaction
from qa_diamond.feishu_client import KEY_FIELD, FeishuTable
from qa_diamond.feishu_export import match_columns, snapshot


CONFIG = "/api/connectors/feishu"
TARGETS = "/api/requirements/feishu/targets"
EXPORTS = "/api/requirements/feishu/exports"
DOC = {"name": "质量", "tableType": "BITABLE", "documentToken": "doc1", "defaultTableId": "tbl1"}
SETTINGS = {"appId": "cli_test", "appSecret": "secret-test", "documents": [DOC], "revision": 0}
TARGET = {"documentToken": "doc1", "tableId": "tbl1", "revision": 1}
AUTH = {"code": 0, "access_token": "access-test"}
CSRF = {"X-CSRF-TOKEN": "test"}


@pytest.fixture
def http(monkeypatch):
    calls, replies = [], []

    def request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        payload = replies.pop(0)
        reply = requests.Response()
        reply.status_code = 200
        reply._content = json.dumps(payload).encode()
        reply._content_consumed = True
        return reply

    monkeypatch.setattr(requests, "request", request)
    return calls, replies


@pytest.fixture
def app(tmp_path, http):
    app = create_app({
        "TESTING": True, "RUNTIME_DIR": str(tmp_path), "ADMIN_PASSWORD": "LocalFixture123!",
        "DB_MODE": "local", "ENCRYPTION_KEY": "",
    })
    with app.app_context():
        execute("UPDATE qd_user SET must_change_password=FALSE")
    yield app
    app.extensions["feishu_exports"].shutdown()


@pytest.fixture
def client(app):
    client = app.test_client()
    with app.app_context():
        admin = one("SELECT id,auth_version FROM qd_user WHERE admin_flag=TRUE")
    with client.session_transaction() as session:
        session.update(user_id=admin["id"], auth_version=admin["auth_version"], csrf="test")
    return client


def ok(**data):
    return {"code": 0, "data": data}


def configure(client):
    result = client.put(CONFIG, json=SETTINGS, headers=CSRF)
    assert result.status_code == 200
    assert result.json["configured"] and not result.json["verified"]
    assert "secret" not in result.text.lower()


def export(client):
    submitted = client.post(EXPORTS, headers=CSRF, json=TARGET)
    assert submitted.status_code == 202
    # Wait for the preceding job on the single-worker executor, without timing sleeps.
    client.application.extensions["feishu_exports"].submit(lambda: None).result(timeout=5)
    return client.get(EXPORTS + "/" + submitted.json["id"]).json


def test_configuration_validation_and_legacy_encryption(app, client, tmp_path):
    assert client.get(CONFIG).json == {
        "appId": "", "configured": False, "documents": [], "verified": False, "verifiedAt": None, "revision": 0,
    }
    assert client.get(TARGETS).json == {"revision": 0, "items": []}
    for changes in ({"revision": False}, {"documents": [DOC, DOC]}, {"appSecret": ""},
                    {"appId": "../invalid"}, {"documents": [dict(DOC, tableType="SHEET", defaultTableId="")]}):
        assert client.put(CONFIG, headers=CSRF, json=SETTINGS | changes).status_code == 400
    configure(client)
    assert client.put(CONFIG, headers=CSRF, json=SETTINGS).status_code == 409
    with app.app_context():
        key_file = tmp_path / "encryption.key"
        assert key_file.stat().st_mode & 0o077 == 0
        key = base64.b64decode(key_file.read_bytes())
        cipher = one("SELECT credential_cipher FROM qd_connector WHERE connector_key='feishu'")["credential_cipher"]
        iv, data = map(base64.b64decode, cipher.split(":"))
        assert len(iv) == 12 and AESGCM(key).decrypt(iv, data, None) == b"secret-test"
    edits = dict(SETTINGS, appSecret="", revision=1, documents=[DOC, dict(DOC, documentToken="DOC1", tableType="SHEET")])
    assert client.put(CONFIG, headers=CSRF, json=dict(edits, appId="cli2")).status_code == 400
    assert client.put(CONFIG, headers=CSRF, json=edits).json["documents"] == edits["documents"]
    assert client.get(TARGETS).json == {"revision": 2, "items": [{"name": "质量", "documentToken": "doc1", "tableId": "tbl1"}]}
    with app.app_context():
        assert one("SELECT credential_cipher,credentials_version FROM qd_connector WHERE connector_key='feishu'") == {
            "credential_cipher": cipher, "credentials_version": 1,
        }
    app.config["ENCRYPTION_KEY"] = base64.b64encode(b"x" * 32).decode()
    assert client.post(CONFIG + "/verify", headers=CSRF).status_code == 503


def test_verify_clears_stale_success_and_redacts_upstream_errors(app, client, http, monkeypatch):
    configure(client)
    verified = datetime(2026, 12, 11, 9, 8, 7)
    monkeypatch.setattr(feishu, "now", lambda: verified)
    calls, replies = http
    replies.extend([AUTH, ok(items=[]), {"code": 456, "msg": "secret-test access-test"}])
    result = client.post(CONFIG + "/verify", headers=CSRF)
    assert result.json["verified"] and result.json["verifiedAt"] == 1796951287000
    with app.app_context():
        assert one("SELECT verified_at FROM qd_connector WHERE connector_key='feishu'")["verified_at"] == verified
    assert calls[0][2]["json"]["client_secret"] == SETTINGS["appSecret"]
    assert calls[1][1].endswith("/apps/doc1/tables/tbl1/fields")
    assert calls[1][2]["headers"]["Authorization"] == "Bearer access-test"
    assert all(not args["allow_redirects"] for _, _, args in calls)
    failed = client.post(CONFIG + "/verify", headers=CSRF)
    assert failed.status_code == 502 and "456" in failed.text
    assert "secret-test" not in failed.text and "access-test" not in failed.text
    assert client.get(CONFIG).json["verifiedAt"] is None


def test_sheet_and_credentials_only_verification(client, http):
    calls, replies = http
    replies.extend([AUTH, ok(sheet={"sheet_id": "tbl1"}), AUTH])
    body = dict(SETTINGS, documents=[dict(DOC, tableType="SHEET")])
    assert client.put(CONFIG, headers=CSRF, json=body).status_code == 200
    assert client.post(CONFIG + "/verify", headers=CSRF).json["verified"]
    assert calls[1][1].endswith("/spreadsheets/doc1/sheets/tbl1")
    assert client.get(TARGETS).json["items"] == []
    assert client.put(CONFIG, headers=CSRF, json=dict(body, revision=1, documents=[])).status_code == 200
    assert client.post(CONFIG + "/verify", headers=CSRF).json["verified"]
    assert len(calls) == 3


def test_verification_cannot_mark_new_configuration_as_valid(client, monkeypatch):
    configure(client)

    def concurrent_edit(*args):
        execute("UPDATE qd_connector SET version=version+1 WHERE connector_key='feishu'")
        return "token"

    monkeypatch.setattr(feishu, "access_token", concurrent_edit)
    monkeypatch.setattr(FeishuTable, "verify", lambda *args: None)
    assert client.post(CONFIG + "/verify", headers=CSRF).status_code == 409
    current = client.get(CONFIG).json
    assert current["revision"] == 2 and not current["verified"]


def test_export_authorization_scope_and_recovery(app, client, http, monkeypatch):
    assert client.get(EXPORTS + "/latest").json is None
    configure(client)
    for changes, status in (({"revision": 0}, 409), ({"tableId": "not-allowed"}, 400), ({"projectId": "unknown"}, 404)):
        assert client.post(EXPORTS, headers=CSRF, json=TARGET | changes).status_code == status
    job = export(client)
    assert job["status"] == "SUCCESS" and job["total"] == 0 and not http[0]
    monkeypatch.setattr(app.extensions["feishu_exports"], "submit", lambda *args: None)
    pending = client.post(EXPORTS, headers=CSRF, json=TARGET).json
    assert pending["status"] == "QUEUED"
    assert client.post(EXPORTS, headers=CSRF, json=TARGET).status_code == 409
    with app.app_context():
        feishu.recover_exports()
    interrupted = client.get(EXPORTS + "/" + pending["id"]).json
    assert interrupted["status"] == "FAILED" and "中断" in interrupted["error"]
    with app.app_context():
        execute("UPDATE qd_feishu_requirement_export SET actor_id='other-admin'")
    assert client.get(EXPORTS + "/" + pending["id"]).status_code == 404
    assert client.get(EXPORTS + "/latest").json is None
    with app.app_context():
        execute("UPDATE qd_user SET admin_flag=FALSE")
    for path in (CONFIG, TARGETS, EXPORTS + "/latest", EXPORTS + "/" + pending["id"]):
        assert client.get(path).status_code == 403
    assert client.put(CONFIG, headers=CSRF, json=SETTINGS).status_code == 403
    assert client.post(CONFIG + "/verify", headers=CSRF).status_code == 403
    assert client.post(EXPORTS, headers=CSRF, json=TARGET).status_code == 403


def seed(count=2):
    with transaction():
        execute("""
            INSERT INTO qd_source(id,edition,base_url,organization_id,credential_cipher,created_at)
            VALUES('s','CENTRAL','local','org','example',CURRENT_TIMESTAMP)
        """)
        for project in ("one", "two", "off"):
            execute("""
                INSERT INTO qd_project(id,source_id,external_id,name,code,source_status,synced_at)
                VALUES(?,'s',?,?,?,'',CURRENT_TIMESTAMP)
            """, project, project, project, project)
            execute("INSERT INTO qd_project_scope VALUES(?,?,TRUE)", project, project != "off")
        for i in range(count + 2):
            execute("""
                INSERT INTO qd_workitem(id,source_id,project_id,external_id,category,serial_number,subject,source_status,
                    owner_name,content_hash,synced_at,workitem_type_id,test_submission_date,source_modified)
                VALUES(?,'s',?,?,?,'','订单验收','进行中','张三','private-hash','2026-12-11 09:08:07','t','2026-12-11',NULL)
            """, f"r{i}", "off" if i == count else "one", f"external-{i}", "Req" if i <= count else "Bug")


def test_snapshot_paging_scope_and_conversion(app):
    with app.app_context():
        seed(205)
        g.user = {"admin_flag": True}
        for project, columns in (
            ("one", [("x", "容量", "NUMBER"), ("y", "成员", "MULTI_USER"), ("flag", "勾选", "BOOLEAN"),
                     ("file", "附件", "ATTACHMENT"), ("missing", "可空", "TEXT")]),
            ("two", [("z", "容量", "TEXT")]),
        ):
            fields = [{"key": key, "label": label, "dataType": kind} for key, label, kind in columns]
            execute("INSERT INTO qd_requirement_field_config VALUES(?,'t',?,1)", project, json.dumps({"fields": fields}))
        raw = {"description": "<p>第一段 &amp; 第二段<br>下一行</p><div>验收</div><script>private-script</script>",
               "workitemType": {"name": "产品需求"}, "unused": "private-raw"}
        extra = {"x": [{"displayValue": "0.50"}], "y": [{"displayName": "李四", "id": "private-id"}, {"name": "王五"}],
                 "flag": False, "file": "private-file", "unused": "private-extra"}
        execute("UPDATE qd_workitem SET raw_fields_json=?,extra_fields_json=? WHERE id='r0'", json.dumps(raw), json.dumps(extra))
        columns, rows = snapshot("")
        assert len(rows) == len({row[KEY_FIELD] for row in rows}) == 205
        assert "private-" not in str(rows)
        first = rows[0]
        assert first["需求描述"] == "第一段 & 第二段\n下一行\n验收"
        assert first["需求类型"] == "产品需求" and first["需求编号"] == "external-0"
        assert first["平台同步时间"] == 1796951287000 and first["云效修改时间"] is None
        assert first["提测时间"] == 1796918400000
        assert first["成员"] == "李四、王五" and first["勾选"] is False and first["可空"] is None
        numeric = next(label for label in columns if label.startswith("容量（") and columns[label] == 2)
        text = next(label for label in columns if label.startswith("容量（") and columns[label] == 1)
        assert first[numeric] == 0.5 and text not in first
        scoped, _ = snapshot("one")
        assert numeric in scoped and text not in scoped
        with pytest.raises(Problem) as disabled:
            snapshot("off")
        assert disabled.value.status == 404
        g.user = {"admin_flag": False, "id": "without-grants"}
        assert not snapshot("")[1]


def test_invalid_local_cells_fail_before_any_http(app, client, http):
    configure(client)
    with app.app_context():
        seed()
        execute("UPDATE qd_workitem SET raw_fields_json=?", json.dumps({"description": "长" * 33_334}, ensure_ascii=False))
    failed = export(client)
    assert failed["status"] == "FAILED" and "需求描述" in failed["error"]
    with app.app_context():
        execute("UPDATE qd_workitem SET raw_fields_json=NULL,extra_fields_json=?", json.dumps({"x": "secret-invalid"}))
        fields = [{"key": "x", "label": "容量", "dataType": "NUMBER"}]
        execute("INSERT INTO qd_requirement_field_config VALUES('one','t',?,1)", json.dumps({"fields": fields}))
    failed = export(client)
    assert failed["status"] == "FAILED" and "容量" in failed["error"] and "secret-invalid" not in failed["error"]
    assert not http[0]


@pytest.mark.parametrize("revoked", [True, False])
def test_recheck_actor_and_settings_before_every_remote_change(app, client, http, monkeypatch, revoked):
    configure(client)
    with app.app_context():
        seed()
    http[1].extend([AUTH, ok(items=[], has_more=False)])
    created = []

    def first_change(table, label, kind):
        created.append(label)
        if revoked:
            execute("UPDATE qd_user SET admin_flag=FALSE")
        else:
            execute("UPDATE qd_connector SET version=version+1 WHERE connector_key='feishu'")

    monkeypatch.setattr(FeishuTable, "create_field", first_change)
    submitted = client.post(EXPORTS, headers=CSRF, json=TARGET)
    assert submitted.status_code == 202
    app.extensions["feishu_exports"].submit(lambda: None).result(timeout=5)
    with app.app_context():
        execute("UPDATE qd_user SET admin_flag=TRUE")
    failed = client.get(EXPORTS + "/" + submitted.json["id"]).json
    assert failed["status"] == "FAILED" and failed["processed"] == 0
    assert failed["addedFields"] == created == [KEY_FIELD]
    assert ("写入权限" if revoked else "配置已变更") in failed["error"]


def test_verified_batch_counts_partial_failure_and_retry(app, client, http, monkeypatch):
    configure(client)
    # A fast retry in the same second must be the latest export.
    monkeypatch.setattr(feishu, "now", lambda: datetime(2026, 12, 11, 9, 8, 7))
    calls, replies = http
    with app.app_context():
        seed()
        g.user = {"admin_flag": True}
        columns, _ = snapshot("")
    fields = [{"field_id": str(i), "field_name": label, "type": kind} for i, (label, kind) in enumerate(columns.items())]
    new = fields.pop()
    first = {"record_id": "first", "fields": {KEY_FIELD: [{"text": "r0"}]}}
    second = {"record_id": "second", "fields": {KEY_FIELD: "r1"}}
    replies.extend([AUTH, ok(items=fields, has_more=False), ok(items=[first], has_more=False),
                    ok(field=new), ok(records=[second]), ok(records=[{"record_id": "unexpected"}])])
    failed = export(client)
    assert failed["status"] == "FAILED" and failed["created"] == failed["processed"] == 1
    assert failed["updated"] == 0 and failed["addedFields"] == [new["field_name"]]
    assert UUID(calls[-2][2]["params"]["client_token"]).version == 4
    assert calls[-2][2]["json"]["records"][0]["fields"][KEY_FIELD] == "r1"
    assert calls[-1][2]["json"]["records"][0]["record_id"] == "first"
    replies.extend([AUTH, ok(items=fields + [new], has_more=False),
                    ok(items=[first], has_more=True, total=2, page_token="next/+"),
                    ok(items=[second], has_more=False, total=2), ok(records=[first, second])])
    retried = export(client)
    assert retried["status"] == "SUCCESS" and retried["created"] == 0
    assert retried["total"] == retried["updated"] == retried["processed"] == 2
    assert calls[-2][2]["params"]["page_token"] == "next/+"
    assert client.get(EXPORTS + "/latest").json == retried


def test_remote_conflicts_and_incomplete_pages(app, http):
    columns = {"测试负责人": 1, "需求名称": 1, "状态": 1}
    remote = {"测试负责人": {"type": 11}, "标题": {"type": 1}, "状态": {"type": 3}}
    assert match_columns(columns, remote) == {"测试负责人": "测试负责人（文本）", "需求名称": "标题", "状态": "状态"}
    for conflict in ({"名称": {"type": 1}}, {"状态": {"type": 2}}, {"标题": {"type": 1, "ui_type": "Email"}}):
        with pytest.raises(Problem) as error:
            match_columns(columns, remote | conflict)
        assert error.value.status == 409
    first = {"record_id": "first", "fields": {KEY_FIELD: "r0"}}
    duplicate = dict(first, record_id="second")
    http[1].extend([ok(items=[first, duplicate], has_more=False), ok(items=[first], has_more=False, total=2)])
    with app.app_context():
        table = FeishuTable("token", "doc1", "tbl1")
        for status in (409, 502):
            with pytest.raises(Problem) as error:
                table.record_ids()
            assert error.value.status == status
