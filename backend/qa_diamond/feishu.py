"""Administrator-only Feishu settings and asynchronous requirement exports."""

import base64
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from flask import Blueprint, current_app, g, jsonify

from .auth import admin, json_body
from .queries import query_route
from .db import Problem, api_value, audit, camel, execute, for_update, now, one, rows, transaction, uid
from .feishu_client import IDENTIFIER, KEY_FIELD, FeishuTable, access_token
from .feishu_export import match_columns, snapshot


bp = Blueprint("feishu", __name__)
bp.before_request(admin)
CONFIG = "/connectors/feishu"
EXPORTS = "/requirements/feishu/exports"


def _vault():
    key = (current_app.config.get("ENCRYPTION_KEY") or "").strip()
    try:
        if not key:
            path = Path(current_app.config["RUNTIME_DIR"]) / "encryption.key"
            path.parent.mkdir(exist_ok=True, parents=True)
            # First-time configuration runs under the connector row lock.
            try:
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                pass
            else:
                with os.fdopen(fd, "wb") as key_file:
                    key_file.write(base64.b64encode(os.urandom(32)))
            key = path.read_bytes().strip()
        raw = base64.b64decode(key, validate=True)
        if len(raw) != 32:
            raise ValueError
        return AESGCM(raw)
    except (ValueError, OSError):
        raise Problem(503, "无法读取加密密钥，请检查密钥文件或 QA_ENCRYPTION_KEY 配置") from None


def _encrypt(secret):
    iv = os.urandom(12)
    cipher = _vault().encrypt(iv, secret.encode(), None)
    return ":".join(base64.b64encode(part).decode() for part in (iv, cipher))


def _decrypt(cipher):
    try:
        iv, data = (base64.b64decode(part, validate=True) for part in cipher.split(":"))
        return _vault().decrypt(iv, data, None).decode()
    except (ValueError, InvalidTag):
        raise Problem(503, "令牌解密失败，请恢复原加密密钥或重新配置令牌") from None


def _configuration(*, lock=False, revision=None, configured=False):
    sql = "SELECT * FROM qd_connector WHERE connector_key='feishu'"
    row = one(for_update(sql) if lock else sql)
    if revision is not None and row["version"] != revision:
        raise Problem(409, "飞书连接器配置已变更，请刷新后重试")
    if configured and not row["credential_cipher"]:
        raise Problem(400, "请先保存飞书连接器配置")
    return row


def _documents():
    documents = rows("""
        SELECT name, table_type, document_token, default_table_id FROM qd_feishu_document
        ORDER BY sort_order, document_token
    """)
    for doc in documents:
        if isinstance(doc["document_token"], bytes):
            doc["document_token"] = doc["document_token"].decode("ascii")
    return [camel(doc) for doc in documents]


def _public(row):
    configured = bool(row["credential_cipher"])
    return {
        "appId": row["app_id"] or "", "configured": configured, "revision": row["version"],
        "documents": _documents(), "verified": configured and row["verified_at"] is not None,
        "verifiedAt": api_value(row["verified_at"]) if configured else None,
    }


def _revision(body):
    revision = body.get("revision")
    if type(revision) is not int or revision < 0:
        raise Problem(400, "请提供有效的连接器版本")
    return revision


def _identifier(body, key, optional=False):
    value = body.get(key)
    if not isinstance(value, str) or not (IDENTIFIER.fullmatch(value) or (optional and value == "")):
        raise Problem(400, f"{key} 标识格式无效")
    return value


def _validated_documents(documents):
    if not isinstance(documents, list) or len(documents) > 100:
        raise Problem(400, "请提供目标文档列表，最多支持 100 个文档")
    tokens, result = set(), []
    for doc in documents:
        if not isinstance(doc, dict) or doc.get("tableType") not in ("BITABLE", "SHEET"):
            raise Problem(400, "目标文档类型无效")
        name = doc.get("name")
        if not isinstance(name, str) or not name.strip() or len(name) > 128:
            raise Problem(400, "请填写不超过 128 字的文档名称")
        token = _identifier(doc, "documentToken")
        table_id = _identifier(doc, "defaultTableId", optional=True)
        if token in tokens:
            raise Problem(400, "目标文档标识重复")
        if doc["tableType"] == "SHEET" and not table_id:
            raise Problem(400, "电子表格需填写工作表标识")
        tokens.add(token)
        result.append((token.encode("ascii"), name.strip(), doc["tableType"], table_id))
    return result


@query_route(bp, CONFIG)
def configuration():
    with transaction():
        return _public(_configuration())


@bp.put(CONFIG)
def save_configuration():
    body = json_body()
    app_id = _identifier(body, "appId")
    documents = _validated_documents(body.get("documents"))
    secret = body.get("appSecret")
    if secret is None:
        secret = ""
    if not isinstance(secret, str) or len(secret) > 4096 or "\n" in secret.strip() or "\r" in secret.strip():
        raise Problem(400, "应用密钥格式无效")
    secret = secret.strip()
    with transaction():
        row = _configuration(lock=True, revision=_revision(body))
        if not secret and (row["app_id"] != app_id or not row["credential_cipher"]):
            raise Problem(400, "请填写应用密钥")
        cipher = _encrypt(secret) if secret else row["credential_cipher"]
        execute("""
            UPDATE qd_connector SET app_id=?, credential_cipher=?, version=version+1,
                credentials_version=credentials_version+?, verified_at=NULL WHERE connector_key='feishu'
        """, app_id, cipher, int(bool(secret)))
        execute("DELETE FROM qd_feishu_document")
        for index, doc in enumerate(documents):
            execute("""
                INSERT INTO qd_feishu_document(document_token,name,table_type,default_table_id,sort_order)
                VALUES(?,?,?,?,?)
            """, *doc, index)
        audit(g.user["id"], "SAVE_CONNECTOR", "feishu")
        return _public(_configuration())


@bp.post(CONFIG + "/verify")
def verify():
    with transaction():
        row = _configuration(lock=True, configured=True)
        docs = _documents()
    try:
        token = access_token(row["app_id"], _decrypt(row["credential_cipher"]))
        if len(docs) == 1 and docs[0]["defaultTableId"]:
            doc = docs[0]
            FeishuTable(token, doc["documentToken"], doc["defaultTableId"]).verify(doc["tableType"])
            message = "飞书应用可访问指定表格"
        else:
            message = "飞书应用凭据有效，本次已验证应用身份"
    except Problem:
        execute("UPDATE qd_connector SET verified_at=NULL WHERE connector_key='feishu' AND version=?", row["version"])
        raise
    with transaction():
        _configuration(lock=True, revision=row["version"], configured=True)
        execute("UPDATE qd_connector SET verified_at=? WHERE connector_key='feishu'", now())
        return {**_public(_configuration()), "message": message}


def _targets():
    return [
        {"name": doc["name"], "documentToken": doc["documentToken"], "tableId": doc["defaultTableId"]}
        for doc in _documents() if doc["tableType"] == "BITABLE" and doc["defaultTableId"]
    ]


@query_route(bp, "/requirements/feishu/targets")
def targets():
    with transaction():
        config = _configuration()
        return {"revision": config["version"], "items": _targets() if config["credential_cipher"] else []}


def _result(job):
    created, updated = job["created_count"], job["updated_count"]
    return {
        "id": job["id"], "status": job["status"], "total": job["total"], "processed": created + updated,
        "created": created, "updated": updated, "addedFields": json.loads(job["added_fields_json"]),
        "error": job["error_message"], "documentToken": job["document_token"], "tableId": job["table_id"],
        "targetName": job["target_name"], "projectId": job["project_id"],
    }


@query_route(bp, EXPORTS + "/latest")
def latest():
    job = one("""
        SELECT * FROM qd_feishu_requirement_export WHERE actor_id=?
        ORDER BY created_at DESC, submit_order DESC, id DESC LIMIT 1
    """, g.user["id"])
    return jsonify(_result(job) if job else None)


@query_route(bp, EXPORTS + "/<job_id>")
def detail(job_id):
    job = one("SELECT * FROM qd_feishu_requirement_export WHERE id=? AND actor_id=?", job_id, g.user["id"])
    if not job:
        raise Problem(404, "记录不存在或无权访问")
    return _result(job)


@bp.post(EXPORTS)
def submit():
    body = json_body()
    document, table = _identifier(body, "documentToken"), _identifier(body, "tableId")
    revision = _revision(body)
    project = body.get("projectId")
    if project is None:
        project = ""
    if not isinstance(project, str) or not re.fullmatch(r"[A-Za-z0-9_-]{0,36}", project):
        raise Problem(400, "项目标识格式无效")
    job_id, actor = uid(), g.user["id"]
    with transaction():
        # Serialize submissions with each other and with connector edits.
        _configuration(lock=True, revision=revision, configured=True)
        target = next((t for t in _targets() if t["documentToken"] == document and t["tableId"] == table), None)
        if not target:
            raise Problem(400, "请选择连接器中配置的飞书多维表格及默认数据表")
        if one("SELECT id FROM qd_feishu_requirement_export WHERE status IN ('QUEUED','RUNNING') LIMIT 1"):
            raise Problem(409, "已有需求写入任务正在执行，请稍后重试")
        if project:
            scope = one(for_update("SELECT project_id FROM qd_project_scope WHERE project_id=? AND business_visible=TRUE"),
                        project)
            if not scope or scope["project_id"] != project:
                raise Problem(404, "记录不存在或无权访问")
        created = now()
        # The connector lock serializes submissions, including retries within one second.
        sequence = one("""
            SELECT COALESCE(MAX(submit_order), -1) + 1 AS next_order
            FROM qd_feishu_requirement_export WHERE actor_id=? AND created_at=?
        """, actor, created)
        execute("""
            INSERT INTO qd_feishu_requirement_export(id,actor_id,document_token,table_id,target_name,project_id,
                connector_revision,status,added_fields_json,created_at,submit_order) VALUES(?,?,?,?,?,?,?,'QUEUED','[]',?,?)
        """, job_id, actor, document, table, target["name"], project, revision, created, sequence["next_order"])
        audit(actor, "EXPORT_REQUIREMENTS_TO_FEISHU", job_id)
    try:
        current_app.extensions["feishu_exports"].submit(_run, current_app._get_current_object(), job_id)
    except RuntimeError:
        _finish(job_id, "FAILED", "服务正在停止，请稍后重新发起写入")
    return detail(job_id), 202


def recover_exports():
    """Recover jobs after restarting the single backend instance serving this database."""
    execute("""
        UPDATE qd_feishu_requirement_export SET status='FAILED', finished_at=?,
            error_message='服务重启中断了写入，请重新发起，已写入的需求会按平台需求 ID 更新'
        WHERE status IN ('QUEUED','RUNNING')
    """, now())
    if "feishu_exports" not in current_app.extensions:
        current_app.extensions["feishu_exports"] = ThreadPoolExecutor(max_workers=1, thread_name_prefix="feishu-export")


def _authorize(job):
    actor = one("SELECT id,enabled,admin_flag,must_change_password FROM qd_user WHERE id=?", job["actor_id"])
    if not actor or not actor["enabled"] or not actor["admin_flag"] or actor["must_change_password"]:
        raise Problem(403, "发起人已失去写入权限，请重新授权后发起")
    g.user = actor
    return _configuration(revision=job["connector_revision"], configured=True)


def _finish(job_id, status, error=""):
    execute("""
        UPDATE qd_feishu_requirement_export SET status=?,finished_at=?,error_message=? WHERE id=?
    """, status, now(), error[:1024], job_id)


def _run(app, job_id):
    with app.app_context():
        try:
            claimed = execute("""
                UPDATE qd_feishu_requirement_export SET status='RUNNING',started_at=? WHERE id=? AND status='QUEUED'
            """, now(), job_id)
            if not claimed:
                return
            job = one("SELECT * FROM qd_feishu_requirement_export WHERE id=?", job_id)
            _authorize(job)
            columns, records = snapshot(job["project_id"])
            execute("UPDATE qd_feishu_requirement_export SET total=? WHERE id=?", len(records), job_id)
            if records:
                config = _authorize(job)
                token = access_token(config["app_id"], _decrypt(config["credential_cipher"]))
                table = FeishuTable(token, job["document_token"], job["table_id"])
                _write(job, table, columns, records)
            _finish(job_id, "SUCCESS")
        except Problem as exc:
            _finish(job_id, "FAILED", exc.message)
        except Exception as exc:
            app.logger.error("飞书需求写入失败 %s %s", job_id, type(exc).__name__)
            _finish(job_id, "FAILED", "写入中断。本次已确认的写入数量已保留，可重新发起核对并补齐其余需求")


def _write(job, table, columns, records):
    remote = table.fields()
    plan = match_columns(columns, remote)
    # Reject duplicate platform IDs before creating any columns.
    existing = table.record_ids() if KEY_FIELD in remote else {}
    added = []
    for source, target in plan.items():
        if target not in remote:
            _authorize(job)
            table.create_field(target, columns[source])
            added.append(target)
            execute("UPDATE qd_feishu_requirement_export SET added_fields_json=? WHERE id=?", json.dumps(added), job["id"])
    for start in range(0, len(records), 100):
        creates, updates = [], []
        for record in records[start:start + 100]:
            fields = {plan[key]: value for key, value in record.items()}
            record_id = existing.get(record[KEY_FIELD])
            if record_id:
                updates.append({"record_id": record_id, "fields": fields})
            else:
                creates.append({"fields": fields})
        for batch, update in ((creates, False), (updates, True)):
            if batch:
                _authorize(job)
                table.write_records(batch, update=update)
                column = "updated_count" if update else "created_count"
                execute(f"UPDATE qd_feishu_requirement_export SET {column}={column}+? WHERE id=?", len(batch), job["id"])
