import re
import secrets
from contextlib import contextmanager
from datetime import timedelta

from flask import Blueprint, g, request, session

from .auth import admin, json_body, password_hash, public_users, temporary_password
from .db import IntegrityError, Problem, audit, camel, execute, for_update, now, one, paged, rows, transaction, uid


bp = Blueprint("system", __name__)
TEMPORARY_PASSWORD_LIFETIME = timedelta(hours=24)


@contextmanager
def _admin_write():
    admin()
    with transaction():
        # Serialize admin changes, including two admins concurrently revoking one another.
        one(for_update("SELECT setting_key FROM qd_setting WHERE setting_key='security-lock'"))
        actor = one(for_update("SELECT admin_flag,enabled,auth_version FROM qd_user WHERE id=?"), g.user["id"])
        if (not actor or not actor["enabled"] or not actor["admin_flag"]
                or actor["auth_version"] != g.user["auth_version"]):
            session.clear()
            raise Problem(401, "账号状态发生变化，请重新登录", "SESSION_REVOKED")
        yield


def _name():
    value = json_body().get("name")
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 40:
        raise Problem(400, "名称长度应为 1 至 40 个字符")
    return value.strip()


def _role(code, name, built_in):
    return {"code": code, "name": name, "builtIn": bool(built_in), "description": "查看授权项目的需求、任务与缺陷"}


@bp.get("/roles")
def roles():
    entries = rows("""
        SELECT code,name,built_in FROM qd_role ORDER BY built_in DESC,
            CASE code WHEN 'DEV' THEN 1 WHEN 'QA' THEN 2 WHEN 'PM' THEN 3 ELSE 4 END,created_at,code
    """)
    return [_role(row["code"], row["name"], row["built_in"]) for row in entries]


@bp.post("/roles")
@bp.put("/roles/<code>")
def save_role(code=None):
    with _admin_write():
        name = _name()
        if name == "系统管理员":
            raise Problem(400, "系统管理权限请在用户管理中单独授予")
        create = code is None
        try:
            if create:
                code = "R" + secrets.token_hex(8)[:15].upper()
                execute("INSERT INTO qd_role(code,name,name_key,created_at) VALUES(?,?,?,?)",
                        code, name, name.casefold(), now())
            else:
                role = one("SELECT code,built_in FROM qd_role WHERE code=?", code)
                if not role:
                    raise Problem(404, "角色不存在")
                if role["built_in"]:
                    raise Problem(400, "内置角色名称固定")
                code = role["code"]
                execute("UPDATE qd_role SET name=?,name_key=? WHERE code=?", name, name.casefold(), code)
        except IntegrityError as exc:
            raise Problem(409, "已存在同名角色") from exc
        audit(g.user["id"], "CREATE_ROLE" if create else "RENAME_ROLE", code)
    return _role(code, name, False)


@bp.get("/departments")
def departments():
    # A parent is only a display relationship. It never grants access to its descendants.
    query = "SELECT d.id,d.name,d.parent_id FROM qd_department d"
    args = []
    if not g.user["admin_flag"]:
        query += " JOIN qd_user_department ud ON ud.department_id=d.id WHERE ud.user_id=?"
        args.append(g.user["id"])
    result = rows(query + """
        ORDER BY d.parent_id IS NOT NULL, d.created_at,
            CASE d.id WHEN 'platform' THEN 1 WHEN 'industry' THEN 2 WHEN 'engineering' THEN 3 ELSE 4 END, d.id
    """, *args)
    return [camel(department) for department in result]


def _department_parent(department_id, body):
    # _admin_write serializes moves so concurrent requests cannot make each other cyclic.
    parents = {d["id"]: d["parent_id"] for d in rows("SELECT id,parent_id FROM qd_department")}
    if department_id is not None and department_id not in parents:
        raise Problem(404, "部门不存在")
    root = next((key for key, parent in parents.items() if parent is None), None)
    if root is None:
        raise Problem(409, "缺少总部，请检查部门数据")
    # Older clients omit parentId. Keep the existing position, or create under headquarters.
    parent = body.get("parentId", parents.get(department_id, root))
    if department_id == root:
        if parent is not None:
            raise Problem(400, "总部不能设置上级部门")
        return None
    if not isinstance(parent, str) or parent not in parents:
        raise Problem(400, "请选择有效的上级部门")
    seen = {department_id}
    current = parent
    while current is not None:
        if current in seen:
            raise Problem(400, "不能将部门移至自身或下级部门")
        seen.add(current)
        current = parents[current]
    return parent


@bp.post("/departments")
@bp.put("/departments/<department_id>")
def save_department(department_id=None):
    with _admin_write():
        name = _name()
        parent = _department_parent(department_id, json_body())
        create = department_id is None
        try:
            if create:
                department_id = uid()
                execute("INSERT INTO qd_department(id,name,name_key,parent_id,created_at) VALUES(?,?,?,?,?)",
                        department_id, name, name.casefold(), parent, now())
            else:
                execute("UPDATE qd_department SET name=?,name_key=?,parent_id=? WHERE id=?",
                        name, name.casefold(), parent, department_id)
        except IntegrityError as exc:
            raise Problem(409, "已存在同名部门") from exc
        audit(g.user["id"], "CREATE_DEPARTMENT" if create else "UPDATE_DEPARTMENT", department_id)
    return {"id": department_id, "name": name, "parentId": parent}


@bp.get("/users")
def users():
    admin()
    search = "%" + request.args.get("q", "").strip() + "%"
    data = paged("""
        SELECT u.id,u.username,u.display_name,u.role_code,u.admin_flag,u.enabled,u.must_change_password,
               u.created_at,r.name AS role_name
        FROM qd_user u LEFT JOIN qd_role r ON r.code=u.role_code
        WHERE u.username LIKE ? OR u.display_name LIKE ? ORDER BY u.created_at DESC,u.id
    """, "SELECT COUNT(*) FROM qd_user WHERE username LIKE ? OR display_name LIKE ?", [search, search],
        request.args.get("page", 1, type=int), request.args.get("pageSize", 20, type=int))
    data["items"] = public_users(data["items"])
    return data


def _get_user(user_id):
    user = one(for_update("SELECT id,enabled,admin_flag FROM qd_user WHERE id=?"), user_id)
    if not user:
        raise Problem(404, "用户不存在")
    return user


def _protect_last_admin(user, is_admin, enabled):
    if user["admin_flag"] and user["enabled"] and not (is_admin and enabled):
        if not one("SELECT id FROM qd_user WHERE admin_flag=TRUE AND enabled=TRUE AND id<>? LIMIT 1", user["id"]):
            raise Problem(400, "至少需要保留一名启用的系统管理员")


def _permissions(data):
    role_code = data.get("roleCode")
    admin_flag = data.get("adminFlag", False)
    if not isinstance(admin_flag, bool):
        raise Problem(400, "系统管理权限无效")
    if not isinstance(role_code, str) or not 1 <= len(role_code) <= 16:
        raise Problem(400, "请选择有效的业务角色")
    role = one("SELECT code FROM qd_role WHERE code=?", role_code)
    if not role or role_code != role["code"]:
        raise Problem(400, "请选择有效的业务角色")
    return role_code, admin_flag


def _save_grants(user_id, data):
    # An omitted field from an older client leaves that grant set intact.
    for entity, field, label in (("project", "projectIds", "项目"), ("department", "departmentIds", "部门")):
        values = data.get(field)
        if values is None:
            continue
        if not isinstance(values, list) or len(values) > 2000 or any(
            not isinstance(value, str) or not 1 <= len(value) <= 36 for value in values
        ):
            raise Problem(400, f"请提供有效的{label}列表，最多 2000 项")
        ids = set(values)
        if ids:
            marks = ",".join("?" for _ in ids)
            existing = rows(f"SELECT id FROM qd_{entity} WHERE id IN ({marks})", *ids)
            if ids != {row["id"] for row in existing}:
                raise Problem(400, f"请选择有效的{label}")
        execute(f"DELETE FROM qd_user_{entity} WHERE user_id=?", user_id)
        for target_id in ids:
            execute(f"INSERT INTO qd_user_{entity}(user_id,{entity}_id) VALUES(?,?)", user_id, target_id)


@bp.post("/users")
def create_user():
    with _admin_write():
        data = json_body()
        username = data.get("username")
        display_name = data.get("displayName")
        if not isinstance(username, str) or not re.fullmatch("[A-Za-z][A-Za-z0-9_.-]{2,31}", username):
            raise Problem(400, "账号须以字母开头，长度为 3 至 32 位")
        if not isinstance(display_name, str) or not 1 <= len(display_name.strip()) <= 80:
            raise Problem(400, "姓名长度应为 1 至 80 个字符")
        role_code, admin_flag = _permissions(data)
        password = temporary_password()
        user_id = uid()
        timestamp = now()
        try:
            execute("""
                INSERT INTO qd_user(id,username,display_name,password_hash,role_code,admin_flag,
                                    must_change_password,password_expires_at,created_at,updated_at)
                VALUES(?,?,?,?,?,?,TRUE,?,?,?)
            """, user_id, username, display_name.strip(), password_hash(password), role_code, admin_flag,
                timestamp + TEMPORARY_PASSWORD_LIFETIME, timestamp, timestamp)
        except IntegrityError as exc:
            raise Problem(409, "账号已存在") from exc
        _save_grants(user_id, data)
        audit(g.user["id"], "CREATE_USER", user_id)
    return {"id": user_id, "temporaryPassword": password, "message": "临时密码有效期 24 小时，请单独保存并交付用户"}


@bp.put("/users/<user_id>/permissions")
def set_permissions(user_id):
    with _admin_write():
        data = json_body()
        role_code, admin_flag = _permissions(data)
        user = _get_user(user_id)
        _protect_last_admin(user, admin_flag, user["enabled"])
        execute("""
            UPDATE qd_user SET role_code=?,admin_flag=?,auth_version=auth_version+1,updated_at=? WHERE id=?
        """, role_code, admin_flag, now(), user["id"])
        _save_grants(user["id"], data)
        audit(g.user["id"], "SET_PERMISSIONS", user["id"])
    if user["id"] == g.user["id"]:
        session.clear()
    return {"message": "角色、部门与项目权限已更新，原会话已失效"}


@bp.put("/users/<user_id>/enabled")
def set_enabled(user_id):
    with _admin_write():
        enabled = json_body().get("enabled")
        if not isinstance(enabled, bool):
            raise Problem(400, "请选择有效的账号状态")
        user = _get_user(user_id)
        if not enabled and user["id"] == g.user["id"]:
            raise Problem(400, "不能禁用当前登录账号")
        _protect_last_admin(user, user["admin_flag"], enabled)
        execute("UPDATE qd_user SET enabled=?,auth_version=auth_version+1,updated_at=? WHERE id=?",
                enabled, now(), user["id"])
        audit(g.user["id"], "ENABLE_USER" if enabled else "DISABLE_USER", user["id"])
    return {"message": "账号状态已更新"}


@bp.post("/users/<user_id>/reset-password")
def reset_password(user_id):
    with _admin_write():
        user = _get_user(user_id)
        if user["id"] == g.user["id"]:
            raise Problem(400, "请在个人密码入口修改自己的密码")
        password = temporary_password()
        timestamp = now()
        execute("""
            UPDATE qd_user SET password_hash=?,must_change_password=TRUE,password_expires_at=?,
                               failed_attempts=0,locked_until=NULL,auth_version=auth_version+1,updated_at=? WHERE id=?
        """, password_hash(password), timestamp + TEMPORARY_PASSWORD_LIFETIME, timestamp, user["id"])
        audit(g.user["id"], "RESET_PASSWORD", user["id"])
    return {"temporaryPassword": password, "message": "原会话已失效，临时密码有效期 24 小时"}
