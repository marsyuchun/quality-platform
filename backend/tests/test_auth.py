import json
import stat
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pymysql

from qa_diamond import create_app
from qa_diamond.db import execute, one, transaction


class AuthTests(unittest.TestCase):
    initial = "AdminInitial123!"
    changed = "AdminChanged123!"

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.app = create_app({
            "TESTING": True, "RUNTIME_DIR": directory.name,
            "ADMIN_USERNAME": "admin", "ADMIN_PASSWORD": self.initial,
        })
        self.admin = self.app.test_client()

    def call(self, client, method, path, data=None, expected=200):
        headers = {}
        if method != "GET":
            csrf = client.get("/api/auth/csrf").get_json()
            headers[csrf["headerName"]] = csrf["token"]
        response = client.open("/api" + path, method=method, json=data, headers=headers)
        self.assertEqual(response.status_code, expected, f"{method} {path}")
        return response.get_json()

    def login(self, client, username, password, expected=200):
        return self.call(client, "POST", "/auth/login", {"username": username, "password": password}, expected)

    def change(self, client, old, new, expected=200):
        return self.call(client, "POST", "/auth/password", {"oldPassword": old, "newPassword": new}, expected)

    def ready_admin(self):
        self.login(self.admin, "admin", self.initial)
        self.change(self.admin, self.initial, self.changed)
        return self.login(self.admin, "admin", self.changed)

    def test_me_summary_returns_only_public_identity_without_grant_queries(self):
        path = "/auth/me?summary=true"
        self.call(self.admin, "GET", path, expected=401)
        login = self.login(self.admin, "admin", self.initial)
        with patch("qa_diamond.auth.rows") as grants:
            summary = self.call(self.admin, "GET", path)
            grants.assert_not_called()
        fields = ("id", "username", "displayName", "roleCode", "roleName",
                  "adminFlag", "enabled", "mustChangePassword", "createdAt")
        self.assertEqual(summary, {field: login[field] for field in fields})
        self.assertIs(summary["mustChangePassword"], True)
        self.assertEqual(self.call(self.admin, "GET", "/auth/me"), login)
        self.assertEqual(self.call(self.admin, "GET", "/auth/me?summary=false"), login)

    def test_me_failure_is_retryable_without_losing_or_rewriting_the_session(self):
        login = self.login(self.admin, "admin", self.initial)
        path = "/api/auth/me?summary=true"
        for stage in ("sessions.one", "auth.one", "sessions.execute"):
            with self.subTest(stage=stage):
                failure = pymysql.OperationalError(2013, "private driver detail")
                with patch("qa_diamond." + stage, side_effect=failure) as query:
                    result = self.admin.get(path)
                self.assertEqual(result.status_code, 503)
                self.assertEqual(result.get_json()["code"], "SESSION_UNAVAILABLE")
                self.assertNotIn(b"private driver detail", result.data)
                self.assertNotIn("Set-Cookie", result.headers)
                self.assertEqual(query.call_count, 1)
                self.assertEqual(self.admin.get(path).get_json()["id"], login["id"])

    def test_user_lookup_timeout_does_not_renew_session(self):
        self.login(self.admin, "admin", self.initial)
        with patch("qa_diamond.auth.one", side_effect=pymysql.OperationalError(2013, "timeout")), \
                patch("qa_diamond.sessions.execute") as renew:
            response = self.admin.get("/api/auth/me?summary=true")
            self.assertEqual(response.status_code, 503)
            renew.assert_not_called()

    def test_renewal_failure_preserves_business_result_and_anonymous_401(self):
        @self.app.post("/api/example")
        def example():
            return {"saved": True}, 201

        self.admin.get("/api/auth/csrf")
        failure = pymysql.OperationalError(2013, "lost connection")
        with patch("qa_diamond.sessions.execute", side_effect=failure):
            self.assertEqual(self.admin.get("/api/auth/me?summary=true").status_code, 401)
        self.ready_admin()
        token = self.admin.get("/api/auth/csrf").get_json()
        with patch("qa_diamond.sessions.execute", side_effect=failure):
            result = self.admin.post("/api/example", headers={token["headerName"]: token["token"]})
        self.assertEqual(result.status_code, 201)
        self.assertTrue(result.get_json()["saved"])

    def test_session_storage_failure_does_not_repeat_or_issue_cookie(self):
        with patch("qa_diamond.sessions.execute", side_effect=pymysql.OperationalError(2013, "timeout")) as write:
            result = self.admin.get("/api/auth/csrf")
        self.assertEqual(write.call_count, 1)
        self.assertEqual(result.status_code, 503)
        self.assertNotIn("Set-Cookie", result.headers)

    def test_csrf_password_gate_rotation_and_admin_protection(self):
        self.call(self.admin, "GET", "/auth/me", expected=401)
        login = {"username": "admin", "password": self.initial}
        response = self.admin.post("/api/auth/login", json=login)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.get_json()["code"], "FORBIDDEN")
        prior = self.admin.get("/api/auth/csrf").get_json()
        user = self.login(self.admin, "admin", self.initial)
        self.assertIs(user["mustChangePassword"], True)
        self.assertEqual(user["roleName"], "研发")
        gate = self.call(self.admin, "GET", "/departments", expected=403)
        self.assertEqual(gate["code"], "PASSWORD_CHANGE_REQUIRED")
        stale = self.admin.post("/api/auth/logout", headers={prior["headerName"]: prior["token"]})
        self.assertEqual(stale.status_code, 403)
        self.change(self.admin, self.initial, "密码" * 15 + "Admin1", 400)
        self.change(self.admin, self.initial, self.initial, 400)
        self.change(self.admin, self.initial, self.changed)
        self.call(self.admin, "GET", "/auth/me", expected=401)
        user = self.login(self.admin, "admin", self.changed)
        self.assertIs(user["mustChangePassword"], False)
        target = "/users/" + user["id"]
        self.call(self.admin, "PUT", target + "/enabled", {"enabled": False}, 400)
        self.call(self.admin, "PUT", target + "/permissions", {"adminFlag": False, "roleCode": "DEV"}, 400)
        self.call(self.admin, "POST", target + "/reset-password", {}, 400)
        self.call(self.admin, "POST", "/auth/logout")
        self.call(self.admin, "GET", "/auth/me", expected=401)

    def test_session_rotation_logout_and_password_revocation(self):
        name = self.app.config["SESSION_COOKIE_NAME"]
        self.admin.get("/api/auth/csrf")
        anonymous = self.admin.get_cookie(name).value
        self.login(self.admin, "admin", self.initial)
        authenticated = self.admin.get_cookie(name).value
        self.assertTrue(anonymous != authenticated)
        second = self.app.test_client()
        second.set_cookie(name, anonymous)
        self.call(second, "GET", "/auth/me", expected=401)
        self.login(second, "admin", self.initial)
        self.change(self.admin, self.initial, self.changed)
        self.call(second, "GET", "/auth/me", expected=401)
        self.login(self.admin, "admin", self.changed)
        authenticated = self.admin.get_cookie(name).value
        self.call(self.admin, "POST", "/auth/logout")
        second.set_cookie(name, authenticated)
        self.call(second, "GET", "/auth/me", expected=401)

    def test_session_sliding_expiration_across_midnight(self):
        start = datetime(2026, 12, 11, 23, 59, 58)
        with patch("qa_diamond.sessions.now", return_value=start) as clock:
            self.login(self.admin, "admin", self.initial)
            with self.app.app_context():
                expires = one("SELECT expires_at FROM qd_session")["expires_at"]
                self.assertEqual(expires, datetime(2026, 12, 12, 0, 29, 58))
            clock.return_value = expires - timedelta(seconds=1)
            self.call(self.admin, "GET", "/auth/me")
            with self.app.app_context():
                renewed = one("SELECT expires_at FROM qd_session")["expires_at"]
                self.assertEqual(renewed, clock.return_value + timedelta(minutes=30))
            clock.return_value = renewed
            self.call(self.admin, "GET", "/auth/me", expected=401)

    def test_department_tree_moves_preserve_subtree_and_reject_loops(self):
        self.ready_admin()
        url = "/departments"
        def save(name, parent, key=None, status=200):
            return self.call(self.admin, "PUT" if key else "POST", url + ("/" + key if key else ""),
                             {"name": name, "parentId": parent}, status)

        def tree():
            return {d["name"]: d for d in self.call(self.admin, "GET", url)}

        initial = tree()
        root = initial["总部"]["id"]
        platform = initial["通用中台事业群"]["id"]
        team = initial["研发效能部"]["id"]
        self.assertEqual(initial["通用中台事业群"]["parentId"], root)
        self.assertEqual(initial["研发效能部"]["parentId"], platform)
        branch = save("测试平台组", team)["id"]
        leaf = save("自动化小组", branch)["id"]
        save("不存在的上级", "missing", status=400)
        save("重复的根", None, status=400)
        save("无效上级", [], status=400)
        save("总部", team, root, 400)
        save("研发效能部", team, team, 400)
        save("错误移动", leaf, platform, 400)
        self.assertEqual(tree(), {**initial,
            "测试平台组": {"id": branch, "name": "测试平台组", "parentId": team},
            "自动化小组": {"id": leaf, "name": "自动化小组", "parentId": branch}})
        save("研发质量部", root, team)
        self.call(self.admin, "PUT", url + "/" + branch, {"name": "平台组"})
        moved = tree()
        self.assertEqual(moved["研发质量部"]["parentId"], root)
        self.assertEqual(moved["平台组"]["parentId"], team)
        self.assertEqual(moved["自动化小组"]["parentId"], branch)

    def test_departments_roles_and_reassigned_permissions(self):
        self.ready_admin()
        initial = self.call(self.admin, "GET", "/departments")
        self.assertTrue(any(row["name"] == "总部" and row["parentId"] is None for row in initial))
        builtins = self.call(self.admin, "GET", "/roles")
        self.assertEqual([r["code"] for r in builtins if r["builtIn"]], ["DEV", "QA", "PM"])
        self.call(self.admin, "PUT", "/roles/QA", {"name": "改名"}, 400)
        self.call(self.admin, "POST", "/roles", {"name": "系统管理员"}, 400)
        role = self.call(self.admin, "POST", "/roles", {"name": " QA 组长 ", "code": " test_lead "}, 201)
        self.assertIs(role["builtIn"], False)
        self.call(self.admin, "POST", "/roles", {"name": "qa 组长", "code": "LEAD"}, 409)
        dept = self.call(self.admin, "POST", "/departments", {"name": "中台"})
        other = self.call(self.admin, "POST", "/departments", {"name": "研发"})
        self.call(self.admin, "POST", "/departments", {"name": " 中台 "}, 409)
        self.call(self.admin, "POST", "/departments", {"name": " "}, 400)
        self.call(self.admin, "POST", "/departments", {"name": "x" * 41}, 400)
        data = {"username": "reader", "displayName": "测试成员", "roleCode": role["code"],
                "departmentIds": [dept["id"], dept["id"]]}
        self.call(self.admin, "POST", "/users", dict(data, roleCode="unknown"), 400)
        created = self.call(self.admin, "POST", "/users", data)
        target = "/users/" + created["id"] + "/permissions"
        reader = self.app.test_client()
        self.login(reader, "reader", created["temporaryPassword"])
        self.change(reader, created["temporaryPassword"], "ReaderChanged123!")
        user = self.login(reader, "reader", "ReaderChanged123!")
        self.assertEqual(user["departmentIds"], [dept["id"]])
        self.assertEqual(user["roleName"], "QA 组长")
        self.assertEqual(self.call(reader, "GET", "/departments"), [dept])
        self.call(reader, "GET", "/users", expected=403)
        for path in ("/departments", "/roles", "/users"):
            self.call(reader, "POST", path, {"name": "越权新增"}, 403)
        self.call(reader, "PUT", target, {"adminFlag": True, "roleCode": "DEV"}, 403)
        self.call(self.admin, "PUT", "/roles/" + role["code"], {"name": "测试负责人", "revision": 1})
        renamed = self.call(self.admin, "PUT", "/departments/" + dept["id"], {"name": "通用中台"})
        self.assertEqual(renamed["id"], dept["id"])
        self.assertEqual(self.call(reader, "GET", "/departments"), [renamed])
        self.assertEqual(self.call(reader, "GET", "/auth/me")["roleName"], "测试负责人")
        self.call(self.admin, "PUT", target, {"roleCode": "QA", "departmentIds": ["missing"]}, 400)
        self.assertEqual(self.call(reader, "GET", "/auth/me")["roleCode"], role["code"])
        self.call(self.admin, "PUT", target, {"roleCode": "QA"})
        self.call(reader, "GET", "/auth/me", expected=401)
        self.assertEqual(self.login(reader, "reader", "ReaderChanged123!")["departmentIds"], [dept["id"]])
        self.call(self.admin, "PUT", target, {"roleCode": "PM", "departmentIds": [dept["id"], other["id"]]})
        self.login(reader, "reader", "ReaderChanged123!")
        self.assertCountEqual(self.call(reader, "GET", "/departments"), [renamed, other])
        extra = self.call(self.admin, "POST", "/departments", {"name": "新部门"})
        self.assertNotIn(extra, self.call(reader, "GET", "/departments"))
        self.call(self.admin, "PUT", target, {"roleCode": "PM", "adminFlag": True})
        self.login(reader, "reader", "ReaderChanged123!")
        self.assertCountEqual(self.call(reader, "GET", "/departments"), initial + [renamed, other, extra])
        self.call(self.admin, "PUT", target, {"roleCode": "PM", "adminFlag": False, "departmentIds": []})
        self.call(reader, "GET", "/users", expected=401)
        self.login(reader, "reader", "ReaderChanged123!")
        self.assertEqual(self.call(reader, "GET", "/departments"), [])
        item = self.call(self.admin, "GET", "/users?q=reader")["items"][0]
        self.assertEqual(item["departmentIds"], [])
        self.assertEqual(item["roleName"], "产品")
        self.assertFalse({"passwordHash", "authVersion", "temporaryPassword"} & item.keys())

    def test_project_grants_retired_and_department_changes_atomic(self):
        self.ready_admin()
        data = dict(username="reader", displayName="用户", roleCode="DEV", departmentIds=["platform"])
        self.call(self.admin, "POST", "/users", dict(data, projectIds=[]), 400)
        created = self.call(self.admin, "POST", "/users", data)
        path = "/users/" + created["id"] + "/permissions"
        self.call(self.admin, "PUT", path, {"roleCode": "PM", "projectIds": []}, 400)
        self.call(self.admin, "PUT", path, {"roleCode": "PM", "departmentIds": ["unknown"]}, 400)
        user = self.call(self.admin, "GET", "/users?q=reader")["items"][0]
        self.assertNotIn("projectIds", user)
        self.assertEqual(user["roleCode"], "DEV")
        self.assertEqual(user["departmentIds"], ["platform"])
        self.call(self.admin, "PUT", path, {"roleCode": "QA", "departmentIds": []})
        self.assertFalse(self.call(self.admin, "GET", "/users?q=reader")["items"][0]["departmentIds"])

    def test_admin_can_change_own_business_role_without_changing_admin_or_departments(self):
        me = self.ready_admin()
        for code in ("", "é", "1lead", "L-X", "LONG" * 5):
            self.call(self.admin, "POST", "/roles", dict(code=code, name="验证"), 400)
        err = self.call(self.admin, "POST", "/roles", dict(code=" qa ", name="验证"), 409)
        self.assertEqual(err["code"], "ROLE_CODE_EXISTS")
        for permissions in ([], ["export"], ["admin"], ["review","review"], [False], {}):
            self.call(self.admin, "POST", "/roles", dict(code="CUSTOM", name="验证", evalPermissions=permissions), 400)
        created = self.call(self.admin, "POST", "/roles", dict(code="cust", name="测试管理员"), 201)
        self.assertEqual(created["code"], "CUST")
        self.assertNotIn("evalPermissions", created)
        legacy = '["export","evidence"]'
        with self.app.app_context(), transaction():
            self.assertIsNone(one("SELECT eval_permissions FROM qd_role WHERE code='CUST'")["eval_permissions"])
            execute("UPDATE qd_role SET eval_permissions=? WHERE code='CUST'", legacy)
            execute("INSERT INTO qd_user_department VALUES(?,'platform')", me["id"])
        roles = self.call(self.admin, "POST", "/roles/query", {})
        self.assertTrue(all("evalPermissions" not in role for role in roles))
        body = dict(name="测试负责", revision=1)
        self.call(self.admin, "PUT", "/roles/CUST", dict(body, evalPermissions=[]), 400)
        self.call(self.admin, "PUT", "/roles/CUST", dict(body, code="QA"), 400)
        self.call(self.admin, "PUT", "/roles/CUST", dict(body, revision=9), 409)
        role = self.call(self.admin, "PUT", "/roles/CUST", body)
        self.assertEqual(role["revision"], 2)
        self.assertNotIn("evalPermissions", role)
        path = "/users/" + me["id"] + "/permissions"
        self.call(self.admin, "PUT", path, dict(roleCode="CUST", adminFlag=False), 400)
        for code in ("CUST", "DEV"):
            self.call(self.admin, "PUT", path, dict(roleCode=code))
            self.call(self.admin, "GET", "/auth/me", expected=401)
            current = self.login(self.admin, "admin", self.changed)
            self.assertEqual(current["roleCode"], code)
            self.assertTrue(current["adminFlag"])
            self.call(self.admin, "GET", "/users")
            with self.app.app_context():
                self.assertTrue(one("SELECT 1 FROM qd_user_department WHERE user_id=? AND department_id='platform'", me["id"]))
                self.assertEqual(json.loads(one("SELECT eval_permissions FROM qd_role WHERE code='CUST'")["eval_permissions"]),
                                 json.loads(legacy))

    def test_lockout_ends_at_the_configured_second(self):
        start = datetime(2026, 12, 11, 23, 59, 58)
        with patch("qa_diamond.auth.now", return_value=start) as clock:
            for _ in range(5):
                self.login(self.admin, "admin", "WrongPassword123!", 401)
            with self.app.app_context():
                until = one("SELECT locked_until FROM qd_user WHERE username='admin'")["locked_until"]
                self.assertEqual(until, start + timedelta(minutes=15))
            clock.return_value = until - timedelta(seconds=1)
            self.login(self.admin, "admin", self.initial, 401)
            clock.return_value = until
            self.login(self.admin, "admin", "WrongPassword123!", 401)
            with self.app.app_context():
                state = one("SELECT failed_attempts,locked_until FROM qd_user WHERE username='admin'")
                self.assertEqual(state, {"failed_attempts": 1, "locked_until": None})
            self.login(self.admin, "admin", self.initial)
            with self.app.app_context():
                state = one("SELECT failed_attempts,locked_until FROM qd_user WHERE username='admin'")
                self.assertEqual(state, {"failed_attempts": 0, "locked_until": None})

    def test_lockout_reset_expiration_and_disabled_accounts(self):
        self.ready_admin()
        reader = self.app.test_client()
        created = self.call(self.admin, "POST", "/users", {
            "username": "reader", "displayName": "测试成员", "roleCode": "QA",
        })
        target = "/users/" + created["id"]
        with self.app.app_context():
            user = one("SELECT created_at,password_expires_at FROM qd_user WHERE id=?", created["id"])
            self.assertIsInstance(user["created_at"], datetime)
            self.assertEqual(user["created_at"].microsecond, 0)
            self.assertEqual(user["password_expires_at"], user["created_at"] + timedelta(hours=24))
        for _ in range(5):
            self.login(reader, "reader", "WrongPassword123!", 401)
        self.login(reader, "reader", created["temporaryPassword"], 401)
        reset = self.call(self.admin, "POST", target + "/reset-password")
        with self.app.app_context():
            user = one("SELECT updated_at,password_expires_at FROM qd_user WHERE id=?", created["id"])
            self.assertEqual(user["password_expires_at"], user["updated_at"] + timedelta(hours=24))
        self.login(reader, "reader", reset["temporaryPassword"])
        self.call(self.admin, "PUT", target + "/enabled", {"enabled": False})
        self.call(reader, "GET", "/auth/me", expected=401)
        self.login(reader, "reader", reset["temporaryPassword"], 401)
        self.call(self.admin, "PUT", target + "/enabled", {"enabled": True})
        with patch("qa_diamond.auth.now", return_value=user["password_expires_at"] + timedelta(seconds=1)):
            self.login(reader, "reader", reset["temporaryPassword"], 401)

    def test_initial_credentials_are_private_and_existing_files_survive(self):
        directory = self.root / "fresh"
        directory.mkdir()
        old = directory / "bootstrap-admin.json"
        old.write_text("existing", encoding="utf-8")
        fresh = create_app({"TESTING": True, "RUNTIME_DIR": str(directory), "ADMIN_PASSWORD": ""})
        self.assertEqual(old.read_text(encoding="utf-8"), "existing")
        generated, = directory.glob("bootstrap-admin-*.json")
        self.assertEqual(stat.S_IMODE(generated.stat().st_mode), 0o600)
        account = json.loads(generated.read_text(encoding="utf-8"))
        with fresh.app_context(), transaction():
            encoded = one("SELECT password_hash FROM qd_user WHERE username=?", account["username"])["password_hash"]
            self.assertNotIn(account["password"], encoded)
            execute("UPDATE qd_user SET password_hash=?", "$2a$" + encoded[4:])
        self.assertTrue(self.login(fresh.test_client(), account["username"], account["password"])["mustChangePassword"])
