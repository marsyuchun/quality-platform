import re
from contextlib import contextmanager
from datetime import timedelta

from flask import Blueprint, current_app, g, session

from .auth import admin, json_body, password_hash, public_users, temporary_password
from .queries import PAGE, query_params, query_route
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


def _require_roles_schema():
    if current_app.config["SCHEMA_VERSION"] not in ("26", "27"):
        raise Problem(503, "角色管理需要数据库 V26", "SCHEMA_UPGRADE_REQUIRED")


def _role(row):
    dto = dict(code=row["code"], name=row["name"], builtIn=bool(row["built_in"]),
               revision=row["revision"], description="岗位标识，评测按所属部门开放")
    if g.user["admin_flag"]:
        dto["userCount"] = row["user_count"]
    return dto


ROLE_QUERY = """SELECT r.code,r.name,r.built_in,r.revision,
                (SELECT COUNT(*) FROM qd_user u WHERE u.role_code=r.code) AS user_count FROM qd_role r"""


@query_route(bp, "/roles")
def roles():
    _require_roles_schema()
    entries = rows(ROLE_QUERY + """ ORDER BY built_in DESC,
            CASE code WHEN 'DEV' THEN 1 WHEN 'QA' THEN 2 WHEN 'PM' THEN 3 ELSE 4 END,created_at,code""")
    return [_role(row) for row in entries]


@bp.post("/roles")
@bp.put("/roles/<code>")
def save_role(code=None):
    _require_roles_schema()
    creating = code is None
    with _admin_write():
        data = json_body()
        name = _name()
        if name == "系统管理员":
            raise Problem(400, "系统管理权限请在用户管理中单独授予")
        if "evalPermissions" in data:
            raise Problem(400, "评测已改为按部门授权，请刷新页面后重试")
        if set(data) - ({"code", "name"} if creating else {"name", "revision"}):
            raise Problem(400, "不能修改角色标识或内置属性")
        if creating:
            value = data.get("code")
            if not isinstance(value, str) or not re.fullmatch("[a-zA-Z][a-zA-Z0-9_]{0,15}", value.strip()):
                raise Problem(400, "角色标识须以英文字母开头，限 1 至 16 位英文字母、数字和下划线", "INVALID_ROLE_CODE")
            code = value.strip().upper()
            if one("SELECT code FROM qd_role WHERE code=?", code):
                raise Problem(409, "角色标识已存在", "ROLE_CODE_EXISTS")
        else:
            role = one(for_update("SELECT code,revision FROM qd_role WHERE code=?"), code)
            if not role or role["code"] != code:
                raise Problem(404, "角色不存在")
            if type(data.get("revision")) is not int:
                raise Problem(400, "请提供有效的角色修订号")
            if role["revision"] != data["revision"]:
                raise Problem(409, "角色已变更，请刷新后重试")
        try:
            if creating:
                execute("INSERT INTO qd_role(code,name,name_key,created_at) VALUES(?,?,?,?)",
                        code, name, name.casefold(), now())
            else:
                execute("UPDATE qd_role SET name=?,name_key=?,revision=revision+1 WHERE code=?",
                        name, name.casefold(), code)
        except IntegrityError as exc:
            if creating and one(for_update("SELECT code FROM qd_role WHERE code=?"), code):
                raise Problem(409, "角色标识已存在", "ROLE_CODE_EXISTS") from exc
            raise Problem(409, "角色名称已存在", "ROLE_NAME_EXISTS") from exc
        audit(g.user["id"], "CREATE_ROLE" if creating else "UPDATE_ROLE", code)
        result = _role(one(ROLE_QUERY + " WHERE r.code=?", code))
    return result, 201 if creating else 200


@query_route(bp, "/departments")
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


@query_route(bp, "/users", f"q {PAGE}")
def users():
    admin()
    search = "%" + query_params.get("q", "").strip() + "%"
    data = paged("""
        SELECT u.id,u.username,u.display_name,u.role_code,u.admin_flag,u.enabled,u.must_change_password,
               u.created_at,r.name AS role_name
        FROM qd_user u LEFT JOIN qd_role r ON r.code=u.role_code
        WHERE u.username LIKE ? OR u.display_name LIKE ? ORDER BY u.created_at DESC,u.id
    """, "SELECT COUNT(*) FROM qd_user WHERE username LIKE ? OR display_name LIKE ?", [search, search],
        query_params.get("page", 1, type=int), query_params.get("pageSize", 20, type=int))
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


def _permissions(data, *, current_admin=False):
    _require_roles_schema()
    if "projectIds" in data or "projectId" in data:
        raise Problem(400, "已取消用户项目授权，请刷新页面后重试")
    role_code = data.get("roleCode")
    admin_flag = data.get("adminFlag", current_admin)
    if not isinstance(admin_flag, bool):
        raise Problem(400, "系统管理权限无效")
    if not isinstance(role_code, str) or not 1 <= len(role_code) <= 16:
        raise Problem(400, "请选择有效的业务角色")
    role = one("SELECT code FROM qd_role WHERE code=?", role_code)
    if not role or role_code != role["code"]:
        raise Problem(400, "请选择有效的业务角色")
    return role_code, admin_flag


def _save_grants(user_id, data):
    if "departmentIds" not in data:
        return
    values = data["departmentIds"]
    if not isinstance(values, list) or len(values) > 2000 or any(
        not isinstance(value, str) or not 1 <= len(value) <= 36 for value in values
    ):
        raise Problem(400, "请提供有效的部门列表，最多 2000 项")
    ids = set(values)
    if ids:
        marks = ",".join("?" for _ in ids)
        existing = rows(f"SELECT id FROM qd_department WHERE id IN ({marks})", *ids)
        if ids != {row["id"] for row in existing}:
            raise Problem(400, "请选择有效的部门")
    execute("DELETE FROM qd_user_department WHERE user_id=?", user_id)
    for target_id in ids:
        execute("INSERT INTO qd_user_department(user_id,department_id) VALUES(?,?)", user_id, target_id)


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
        user = _get_user(user_id)
        role_code, admin_flag = _permissions(data, current_admin=bool(user["admin_flag"]))
        _protect_last_admin(user, admin_flag, user["enabled"])
        execute("""
            UPDATE qd_user SET role_code=?,admin_flag=?,auth_version=auth_version+1,updated_at=? WHERE id=?
        """, role_code, admin_flag, now(), user["id"])
        _save_grants(user["id"], data)
        audit(g.user["id"], "SET_PERMISSIONS", user["id"])
    if user["id"] == g.user["id"]:
        session.clear()
    return {"message": "角色和部门权限已更新，原会话已失效"}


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


# Dictionary codes are protocol constants. Only labels, ordering and execution availability are editable.
def _dictionary_item(row):
    editable = {'执行方式': ['label', 'sortOrder', 'enabled'], '评测维度': ['label', 'sortOrder']}.get(row['type'], [])
    return dict(camel(row), enabled=bool(row['enabled']), readOnly=not editable, editableFields=editable)


@query_route(bp, '/dictionary-items', "type includeDisabled")
def dictionary_items():
    from .evaluation.common import guard
    guard()
    kind = query_params.get('type')
    if kind not in ('执行方式', '评测维度', '测试身份'):
        raise Problem(422, '未知字典类型')
    include_disabled = query_params.get('includeDisabled') in ('true', '1')
    if include_disabled:
        admin()
    records = rows("SELECT * FROM qd_dict_item WHERE type=? AND (?=1 OR enabled=1) ORDER BY sort_order,code",
                   kind, int(include_disabled))
    return dict(items=[_dictionary_item(r) for r in records], total=len(records))


@bp.put('/dictionary-items/<identifier>')
def update_dictionary_item(identifier):
    from .evaluation.common import body, check_revision, guard, text
    guard()
    with _admin_write():
        item = one(for_update("SELECT * FROM qd_dict_item WHERE id=?"), identifier)
        if not item:
            raise Problem(404, '字典项不存在')
        data = body()
        check_revision(item, data)
        fields = _dictionary_item(item)['editableFields']
        if not fields or set(data)-{'revision'}-set(fields) or not set(data).intersection(fields):
            raise Problem(422, '字典项或所选字段只读')
        label = text(data.get('label', item['label']), '字典名称', 40)
        order = data.get('sortOrder', item['sort_order'])
        enabled = data.get('enabled', bool(item['enabled']))
        if type(order) is not int or not 0 <= order <= 999 or type(enabled) is not bool:
            raise Problem(422, '排序须为 0 至 999 的整数，启用状态须为布尔值')
        if item['type'] == '评测维度' and re.fullmatch('[dD][0-9]+', label):
            raise Problem(422, '请使用可读的维度名称')
        execute("""UPDATE qd_dict_item SET label=?,sort_order=?,enabled=?,revision=revision+1,
                   updated_by=?,updated_at=? WHERE id=?""", label, order, enabled, g.user['id'], now(), identifier)
        audit(g.user['id'], 'EDIT_DICTIONARY', identifier)
        return _dictionary_item(one("SELECT * FROM qd_dict_item WHERE id=?", identifier))
