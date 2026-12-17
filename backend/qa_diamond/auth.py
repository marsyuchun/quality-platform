import json
import os
import re
import secrets
from datetime import timedelta
from pathlib import Path

import bcrypt
from flask import Blueprint, current_app, g, request, session

from .db import Problem, audit, camel, execute, for_update, now, one, rows, transaction, uid
from .sessions import session_operation


bp = Blueprint("auth", __name__)
CSRF_HEADER = "X-CSRF-TOKEN"
PUBLIC_PATHS = {
    "/api/health", "/actuator/health", "/api/system/info", "/api/auth/csrf", "/api/auth/login",
}
PASSWORD_PATHS = {"/api/auth/me", "/api/auth/password", "/api/auth/logout"}
LOGIN_FAILURE = "登录失败，账号或密码不正确、已停用或暂时锁定"
USER_FIELDS = (
    "id", "username", "display_name", "role_code", "admin_flag", "enabled", "must_change_password", "created_at",
)


def temporary_password():
    return "Qd9!" + secrets.token_urlsafe(18)


def password_hash(password):
    rounds = 4 if current_app.testing else 12
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=rounds)).decode()


def _matches(password, encoded):
    try:
        raw = password.encode()
        return len(raw) <= 72 and bcrypt.checkpw(raw, encoded.encode())
    except ValueError:
        return False


def _write_initial_credentials(username, password):
    directory = Path(current_app.config["RUNTIME_DIR"])
    directory.mkdir(parents=True, exist_ok=True)
    filename = directory / "bootstrap-admin.json"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    try:
        descriptor = os.open(filename, flags, 0o600)
    except FileExistsError:
        filename = directory / f"bootstrap-admin-{now():%Y%m%d-%H%M%S}-{secrets.token_hex(4)}.json"
        descriptor = os.open(filename, flags, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        json.dump({"username": username, "password": password, "instruction": "首次登录必须修改密码"},
                  stream, ensure_ascii=False)
    current_app.logger.info("初始管理员凭证已生成到 %s，首次登录需修改密码", filename)


def bootstrap():
    current_app.extensions["dummy_password_hash"] = password_hash(temporary_password())
    with transaction():
        if not one(for_update("SELECT setting_key FROM qd_setting WHERE setting_key='security-lock'")):
            execute("INSERT INTO qd_setting(setting_key,setting_value) VALUES('security-lock','1')")
        if one("SELECT id FROM qd_user LIMIT 1"):
            return
        username = current_app.config["ADMIN_USERNAME"].strip()
        display_name = current_app.config["ADMIN_DISPLAY_NAME"].strip()
        if not username or len(username) > 32 or not 1 <= len(display_name) <= 80:
            raise RuntimeError("请检查初始管理员账号和姓名")
        configured = current_app.config.get("ADMIN_PASSWORD") or ""
        password = configured if configured.strip() else temporary_password()
        if len(password) < 12 or len(password.encode()) > 72:
            raise RuntimeError("初始管理员密码至少 12 位，UTF-8 编码后最多 72 字节")
        execute("""
            INSERT INTO qd_user(id, username, display_name, password_hash, role_code, admin_flag,
                                must_change_password, created_at, updated_at)
            VALUES(?, ?, ?, ?, 'DEV', TRUE, TRUE, ?, ?)
        """, uid(), username, display_name, password_hash(password), now(), now())
        if not configured.strip():
            _write_initial_credentials(username, password)


def json_body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise Problem(400, "请输入有效的 JSON 对象")
    return data


def admin():
    if not g.user["admin_flag"]:
        raise Problem(403, "此操作需要系统管理权限")


def project_clause(column, args):
    if g.user["admin_flag"]:
        return "1=1"
    args.append(g.user["id"])
    return f"{column} IN (SELECT project_id FROM qd_user_project WHERE user_id=?)"


def require_project(project_id):
    args = [project_id]
    scope = project_clause("id", args)
    project = one("SELECT id FROM qd_project WHERE id=? AND " + scope, *args)
    if not project:
        raise Problem(404, "记录不存在或无权访问")
    return project


def _public_identity(user):
    item = camel({field: user[field] for field in USER_FIELDS})
    for key in ("enabled", "adminFlag", "mustChangePassword"):
        item[key] = bool(item[key])
    item["roleName"] = user.get("role_name") or user["role_code"]
    return item


def public_users(users):
    """Load grants for the whole page in two queries."""
    if not users:
        return []
    by_id = {}
    for user in users:
        item = _public_identity(user)
        item["projectIds"] = []
        item["departmentIds"] = []
        by_id[user["id"]] = item
    marks = ",".join("?" for _ in by_id)
    for entity, field in (("project", "projectIds"), ("department", "departmentIds")):
        grants = rows(f"""
            SELECT user_id, {entity}_id AS target_id FROM qd_user_{entity}
            WHERE user_id IN ({marks}) ORDER BY {entity}_id
        """, *by_id)
        for grant in grants:
            by_id[grant["user_id"]][field].append(grant["target_id"])
    return list(by_id.values())


@bp.before_app_request
def authorize():
    path = request.path
    if not path.startswith(("/api/", "/actuator/")):
        return
    if "session_error" in g:
        raise g.session_error
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        token = session.get("csrf")
        supplied = request.headers.get(CSRF_HEADER, "")
        if not token or not secrets.compare_digest(token.encode(), supplied.encode()):
            raise Problem(403, "请求校验失败，请刷新页面后重试", "FORBIDDEN")
    if path in PUBLIC_PATHS:
        return
    if not session.get("user_id"):
        raise Problem(401, "请先登录", "UNAUTHENTICATED")
    with session_operation("user_lookup"):
        user = one("""
            SELECT u.id,u.username,u.display_name,u.role_code,u.admin_flag,u.enabled,u.must_change_password,
                   u.created_at,u.auth_version,r.name AS role_name
            FROM qd_user u LEFT JOIN qd_role r ON r.code=u.role_code WHERE u.id=?
        """, session["user_id"])
    if not user or not user["enabled"] or user["auth_version"] != session.get("auth_version"):
        session.clear()
        raise Problem(401, "账号状态发生变化，请重新登录", "SESSION_REVOKED")
    if user["must_change_password"] and path not in PASSWORD_PATHS:
        raise Problem(403, "请先修改初始密码", "PASSWORD_CHANGE_REQUIRED")
    g.user = user


@bp.get("/auth/csrf")
def csrf():
    if not session.get("csrf"):
        session["csrf"] = secrets.token_urlsafe(32)
    return {"headerName": CSRF_HEADER, "token": session["csrf"]}


@bp.post("/auth/login")
def login():
    data = json_body()
    username = data.get("username")
    password = data.get("password")
    if (not isinstance(username, str) or not username.strip() or len(username) > 32
            or not isinstance(password, str) or not password.strip() or len(password) > 128):
        raise Problem(400, "请填写有效的账号和密码")
    with transaction():
        user = one(for_update("SELECT * FROM qd_user WHERE username=?"), username.strip())
        encoded = user["password_hash"] if user else current_app.extensions["dummy_password_hash"]
        matched = _matches(password, encoded)
        current = now()
        if not user or not user["enabled"] or (user["locked_until"] and user["locked_until"] > current):
            raise Problem(401, LOGIN_FAILURE)
        if not matched:
            failures = 1 if user["locked_until"] else user["failed_attempts"] + 1
            execute("UPDATE qd_user SET failed_attempts=?, locked_until=? WHERE id=?",
                    failures, current + timedelta(minutes=15) if failures >= 5 else None, user["id"])
        elif user["password_expires_at"] and user["password_expires_at"] <= current:
            raise Problem(401, LOGIN_FAILURE)
        else:
            execute("UPDATE qd_user SET failed_attempts=0,locked_until=NULL WHERE id=?", user["id"])
            audit(user["id"], "LOGIN", user["id"])
            role = one("SELECT name FROM qd_role WHERE code=?", user["role_code"])
            user["role_name"] = role["name"] if role else user["role_code"]
            result = public_users([user])[0]
    # Commit the failed attempt before rejecting the login.
    if not matched:
        raise Problem(401, LOGIN_FAILURE)
    session.clear()
    session["user_id"] = user["id"]
    session["auth_version"] = user["auth_version"]
    return result


@bp.get("/auth/me")
def me():
    if request.args.get("summary", "").lower() == "true":
        return _public_identity(g.user)
    return public_users([g.user])[0]


@bp.post("/auth/password")
def change_password():
    data = json_body()
    old = data.get("oldPassword")
    new = data.get("newPassword")
    if not isinstance(old, str) or not old.strip():
        raise Problem(400, "请填写当前密码")
    if not isinstance(new, str) or not 12 <= len(new) <= 72 or len(new.encode()) > 72:
        raise Problem(400, "新密码至少 12 位，UTF-8 编码后最多 72 字节")
    if new == old or not re.search("[A-Za-z]", new) or not re.search("[0-9]", new):
        raise Problem(400, "新密码需包含字母和数字，且不能与旧密码相同")
    user_id = g.user["id"]
    with transaction():
        user = one(for_update("SELECT password_hash,auth_version FROM qd_user WHERE id=?"), user_id)
        if not user or user["auth_version"] != g.user["auth_version"]:
            raise Problem(401, "账号状态发生变化，请重新登录", "SESSION_REVOKED")
        if not _matches(old, user["password_hash"]):
            raise Problem(400, "当前密码不正确")
        execute("""
            UPDATE qd_user SET password_hash=?,must_change_password=FALSE,password_expires_at=NULL,
                               auth_version=auth_version+1,updated_at=? WHERE id=?
        """, password_hash(new), now(), user_id)
        audit(user_id, "CHANGE_PASSWORD", user_id)
    session.clear()
    return {"message": "密码已修改，请重新登录"}


@bp.post("/auth/logout")
def logout():
    session.clear()
    return {"message": "已退出登录"}
