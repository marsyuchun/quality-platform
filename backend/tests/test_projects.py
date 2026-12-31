import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from flask import g

from qa_diamond import create_app
from qa_diamond.db import Problem, execute, one, transaction
from qa_diamond.feishu_export import snapshot


FIXED = ["subject", "sourceStatus", "ownerName", "priority", "testSubmissionDate", "plannedFinish", "testOwner"]


class ProjectTests(unittest.TestCase):
    def setUp(self):
        runtime = tempfile.TemporaryDirectory()
        self.addCleanup(runtime.cleanup)
        self.app = create_app({
            "TESTING": True, "RUNTIME_DIR": runtime.name, "ADMIN_USERNAME": "admin",
            "ADMIN_PASSWORD": "AdminInitial123!",
        })
        with self.app.app_context(), transaction():
            execute("UPDATE qd_user SET must_change_password=FALSE WHERE username='admin'")
            execute("""
                INSERT INTO qd_user(id,username,display_name,password_hash,role_code,must_change_password,created_at,updated_at)
                VALUES('reader','reader','测试成员','fixture','QA',FALSE,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)
            """)
            execute("""
                INSERT INTO qd_source(id,edition,base_url,organization_id,credential_cipher,created_at)
                VALUES('src','CENTRAL','https://openapi-rdc.aliyuncs.com','org','unused',CURRENT_TIMESTAMP)
            """)
            execute("INSERT INTO qd_user_department VALUES('reader','platform')")
            for project, code in (("visible", "ABC"), ("off", ""), ("hidden", "DEF"), ("archived", "OLD")):
                execute("""
                    INSERT INTO qd_project(id,source_id,external_id,name,code,source_status,synced_at)
                    VALUES(?,'src',?,?,?,'','2026-12-11 09:08:07')
                """, project, "external-" + project, project, code)
                if project != "archived":
                    execute("INSERT INTO qd_project_scope(project_id,business_visible,default_eligible) VALUES(?,?,?)",
                            project, project != "off", project != "visible")
                if project != "hidden":
                    execute("INSERT INTO qd_user_project(user_id,project_id) VALUES('reader',?)", project)
                self.seed_item("req-" + project, project, "Req", "订单 ABC_10%", "进行中")
                self.seed_item("bug-" + project, project, "Bug", "支付失败", "处理中" if project == "visible" else "其他状态")
            self.seed_item("req-second", "visible", "Req", "登录", "开发,联调", "2026-12-11 23:59:58")
            self.seed_item("req-third", "visible", "Req", "支付", "测试中", "2026-12-12 00:00:00")
            self.seed_item("bug-second", "visible", "Bug", "登录失败", "已解决", "2026-12-11 23:59:58")
            self.seed_item("task", "visible", "Task", "开发任务", "进行中")
            execute("UPDATE qd_project SET department_id=CASE WHEN id='hidden' THEN 'industry' ELSE 'platform' END")
            execute("UPDATE qd_workitem SET department_id=CASE WHEN project_id='visible' THEN 'platform' ELSE 'industry' END")
            for req, target, kind in (
                ("req-visible", "bug-visible", "SUB"), ("req-visible", "bug-visible", "ASSOCIATED"),
                ("req-visible", "task", "SUB"), ("req-hidden", "bug-visible", "ASSOCIATED"),
                ("req-visible", "bug-hidden", "ASSOCIATED"),
            ):
                execute("INSERT INTO qd_relation(requirement_id,target_id,relation_type,synced_at) "
                        "VALUES(?,?,?,CURRENT_TIMESTAMP)", req, target, kind)
        with self.app.app_context():
            self.reader = self.client("reader")
            self.admin = self.client("admin")

    def client(self, username):
        user = one("SELECT id,auth_version FROM qd_user WHERE username=?", username)
        client = self.app.test_client()
        with client.session_transaction() as session:
            session.update(user_id=user["id"], auth_version=user["auth_version"], csrf="token")
        return client

    @staticmethod
    def seed_item(identifier, project, category, subject, status, modified=None):
        execute("""
            INSERT INTO qd_workitem(id,source_id,project_id,external_id,category,serial_number,subject,source_status,
                owner_name,content_hash,synced_at,workitem_type_id,source_modified)
            VALUES(?,'src',?,?,?,?,?,?,'产品','hash',CURRENT_TIMESTAMP,'type',?)
        """, identifier, project, identifier, category, identifier.upper(), subject, status, modified)

    def call(self, path, body=None, expected=200, client=None):
        if "departmentId=" not in path and not path.endswith("/department"):
            path += ("&" if "?" in path else "?") + "departmentId=platform"
        response = (client or self.reader).open("/api" + path, method="GET" if body is None else "PUT",
                                                json=body, headers={"X-CSRF-TOKEN": "token"})
        self.assertEqual(response.status_code, expected, f"{path}: {response.get_data(as_text=True)}")
        return response.get_json()

    def post(self, path, body, expected=200, client=None):
        response = (client or self.admin).post("/api" + path, json=body, headers={"X-CSRF-TOKEN": "token"})
        self.assertEqual(response.status_code, expected, f"{path}: {response.get_data(as_text=True)}")
        return response.get_json()

    def new_project(self):
        return self.post("/projects", dict(name="独立项目", code="STANDALONE", departmentId="platform"), 201)["id"]

    def test_deletion_requires_admin_and_strict_revision(self):
        key = self.new_project()
        url = f"/projects/{key}/delete"
        for item in self.post("/projects/query", {"departmentId": "platform"}, client=self.reader)["items"]:
            self.assertNotIn("canDelete", item)
        self.assertEqual(self.post(url, {"revision": 1}, 403, self.reader)["code"], "ACCESS_DENIED")
        self.post("/projects/missing/delete", {"revision": 1}, 403, self.reader)
        self.assertEqual(self.admin.post("/api" + url, json={"revision": 1}).status_code, 403)
        for body in ({}, {"revision": True}, {"revision": "1"}, {"revision": 0}, {"revision": -1},
                     {"revision": 1, "force": True}, {"revision": 1, "canDelete": True}):
            self.post(url, body, 400)
        self.post(url + "?revision=1", {"revision": 1}, 400)
        dup = self.admin.post("/api" + url, data='{"revision":2,"revision":1}', content_type="application/json",
                              headers={"X-CSRF-TOKEN": "token"})
        self.assertEqual(dup.status_code, 400)
        edit = dict(name="更新项目", departmentId="platform", revision=1)
        updated = self.post(f"/projects/{key}/update", edit)
        self.assertEqual((updated["revision"], updated["name"]), (2, "更新项目"))
        self.assertEqual(self.post(url, {"revision": 1}, 409)["code"], "PROJECT_REVISION_CONFLICT")
        self.assertEqual(self.post(url, {"revision": 2}), {"id": key, "deleted": True, "message": "项目已删除"})
        self.post(url, {"revision": 2}, 404)
        self.post(f"/projects/{key}/update", dict(edit, revision=3), 404)
        self.call(f"/projects/{key}", dict(edit, revision=3), 404, self.admin)
        with self.app.app_context():
            self.assertEqual(one("SELECT COUNT(*) n FROM qd_audit WHERE action_code='DELETE_PROJECT' AND target_id=?",
                                 key)["n"], 1)
            row = one("SELECT name,revision,updated_at FROM qd_project WHERE id=?", key)
            self.assertEqual((row["name"], row["revision"]), ("更新项目", 3))
            self.assertIsNotNone(row["updated_at"])
        for name, code, error in (("新名称", "STANDALONE", "PROJECT_CODE_EXISTS"),
                                  ("更新项目", "OTHER", "PROJECT_NAME_EXISTS")):
            body = dict(name=name, departmentId="platform", code=code)
            self.assertEqual(self.post("/projects", body, 409)["code"], error)

    def test_any_requirement_blocks_deletion_including_new_public_closed_and_outside_department(self):
        key = self.new_project()
        before = self.post("/projects/query", {"departmentId": "platform"})["items"]
        self.assertEqual(before, self.call("/projects", client=self.admin)["items"])
        decisions = {row["id"]: row["canDelete"] for row in before}
        self.assertIs(decisions[key], True)
        self.assertIs(decisions["visible"], False)
        # The only requirement on this unselectable project belongs to another department.
        self.assertIs(decisions["off"], False)
        with self.app.app_context(), transaction():
            self.seed_item("recent", key, "Req", "确认期间新增", "已关闭")
        for identifier in ("off", key, "visible"):
            result = self.post(f"/projects/{identifier}/delete", {"revision": 1}, 409)
            self.assertEqual(result, {"code": "PROJECT_HAS_REQUIREMENTS", "message": "该项目下存在需求，无法删除"})
        item, = self.call("/projects?q=STANDALONE", client=self.admin)["items"]
        self.assertIs(item["canDelete"], False)
        self.assertEqual(item["revision"], 1)
        with self.app.app_context():
            self.assertIsNone(one("SELECT id FROM qd_audit WHERE action_code='DELETE_PROJECT'"))

    def test_project_deletion_keeps_workitem_history_and_rejects_stale_scopes(self):
        key = self.new_project()
        query = "?projectId=" + key
        with self.app.app_context(), transaction():
            execute("UPDATE qd_workitem SET project_id=? WHERE id IN ('task','bug-visible','bug-hidden')", key)
        self.call("/requirements/follow-query" + query, {"filters": {"q": "保留偏好"}})
        self.post(f"/projects/{key}/delete", {"revision": 1})
        for path in ("/projects", "/projects/options", "/projects/options?scope=directory"):
            self.assertNotIn(key, [r["id"] for r in self.call(path, client=self.admin)["items"]])
        self.assertNotIn(key, [r["id"] for r in self.post("/projects/options/query", {})["items"]])
        for path in ("/requirements", "/defects", "/requirements/follow-query"):
            self.call(path + query, expected=404)
            self.post(path + "/query", {"departmentId": "platform", "projectId": key}, 404)
        self.call("/requirements/columns" + query, {"visibleKeys": None}, 404)
        self.call("/requirements/follow-query" + query, {"filters": None}, 404)
        for path in ("/workitems/task", "/defects/bug-visible"):
            item = self.call(path)
            self.assertEqual(item["projectName"], "独立项目")
            self.assertNotIn("projectId", item)
            self.assertEqual([r["id"] for r in item["requirements"]], ["req-visible"])
        self.call("/defects/bug-hidden", expected=404)
        self.assertEqual(self.call("/defects")["total"], 2)
        with self.app.app_context():
            self.assertIsNotNone(one("SELECT filters_json FROM qd_requirement_follow_query WHERE project_scope=?", key))
            g.user = {"admin_flag": True}
            with self.assertRaises(Problem) as error:
                snapshot(key)
            self.assertEqual(error.exception.status, 404)
        target = dict(documentToken="doc1", tableId="tbl1", name="测试")
        with patch("qa_diamond.feishu._configuration"), patch("qa_diamond.feishu._targets", return_value=[target]), \
                patch.object(self.app.extensions["feishu_exports"], "submit") as submit:
            self.post("/requirements/feishu/exports", dict(target, projectId=key, revision=1), 404)
            submit.assert_not_called()

    def test_failed_delete_audit_rolls_back_directory_and_revision(self):
        key = self.new_project()
        with patch("qa_diamond.projects.audit", side_effect=RuntimeError("审计异常")):
            with self.assertRaisesRegex(RuntimeError, "审计异常"):
                self.post(f"/projects/{key}/delete", {"revision": 1})
        item, = self.call("/projects?q=STANDALONE", client=self.admin)["items"]
        self.assertEqual(item["revision"], 1)
        self.assertIs(item["canDelete"], True)
        self.post(f"/projects/{key}/delete", {"revision": 1})

    def test_parallel_update_and_delete_commit_only_one_change(self):
        key = self.new_project()
        with self.app.app_context():
            other = self.client("admin")
        path = f"/api/projects/{key}/"
        headers = {"X-CSRF-TOKEN": "token"}
        with ThreadPoolExecutor(2) as pool:
            edit = pool.submit(self.admin.post, path + "update", headers=headers,
                               json=dict(name="项目改名", departmentId="platform", revision=1))
            remove = pool.submit(other.post, path + "delete", headers=headers, json={"revision": 1})
        self.assertIn((edit.result().status_code, remove.result().status_code), [(200, 409), (404, 200)])
        with self.app.app_context():
            self.assertEqual(one("SELECT revision FROM qd_project WHERE id=?", key)["revision"], 2)
            self.assertEqual(one("SELECT COUNT(*) n FROM qd_audit WHERE target_id=? AND "
                                 "action_code IN ('UPDATE_PROJECT','DELETE_PROJECT')", key)["n"], 1)

    def test_directory_business_and_history_have_distinct_scopes(self):
        entries = self.call("/projects")["items"]
        self.assertEqual([x["projectNumber"] for x in entries], ["ABC","external-off"])
        self.assertEqual([x["departmentId"] for x in entries], ["platform","platform"])
        self.assertTrue(all(x["syncedAt"] == 1796951287000 for x in entries))
        self.assertEqual(self.call("/projects?q=TERnal-O")["total"], 1)
        self.assertEqual(self.call("/projects/options")["items"], [
            {"id": "visible", "name": "visible", "code": "ABC", "defaultEligible": False},
        ])
        self.call("/projects/options?scope=directory", expected=403)
        self.assertEqual(self.call("/projects/options?scope=directory", client=self.admin)["total"], 2)
        self.assertEqual(self.call("/projects/options?scope=business", client=self.admin)["total"], 1)
        self.call("/requirements?projectId=hidden", expected=404)
        self.call("/requirements?projectId=off", client=self.admin, expected=404)
        self.call("/requirements/req-archived", expected=404)
        self.call("/defects/bug-off", expected=404)
        self.call("/projects/options?scope=unknown", expected=400)
        self.call("/requirements?page=bad", expected=400)

    def test_task_versions_only_returned_on_request_for_visible_items(self):
        with self.app.app_context(), transaction():
            execute("UPDATE qd_workitem SET raw_fields_json=?,extra_fields_json=? WHERE category='Req'",
                    json.dumps({"versions": [{"name": "v2"}], "description": "仅限详情"}),
                    json.dumps({"native:versions": ["v1"]}))
        path = "/requirements?status=进行中"
        self.assertNotIn("versions", self.call(path)["items"][0])
        page = self.call(path + "&includeVersions=true")
        self.assertEqual(page["total"], 1)
        item, = page["items"]
        self.assertEqual(item["id"], "req-visible")
        self.assertIsNone(item["sourceModified"])
        self.assertEqual(item["versions"], [{"name": "v2"}])
        self.assertFalse({"rawFields", "rawFieldsJson", "extraFieldsJson", "contentHash"} & item.keys())
        with self.app.app_context(), transaction():
            execute("UPDATE qd_workitem SET raw_fields_json=NULL WHERE id='req-visible'")
        self.assertEqual(self.call(path + "&includeVersions=true")["items"][0]["versions"], ["v1"])

    def test_task_summary_skips_column_queries_and_preserves_scope_filters_and_paging(self):
        path = "/requirements?summary=true&includeVersions=true"
        with patch("qa_diamond.projects.requirement_profiles", return_value={}) as profiles, \
                patch("qa_diamond.projects.user_columns", return_value=[]) as columns:
            page = self.call(path + "&status=开发,联调&status=测试中&q=req&page=2&pageSize=1")
            profiles.assert_not_called()
            columns.assert_not_called()
        self.assertCountEqual(page.pop("statusOptions"), ["进行中", "开发,联调", "测试中"])
        self.assertEqual(page, {
            "total": 2, "page": 2, "pageSize": 1,
            "items": [{"id": "req-second", "subject": "登录", "serialNumber": "REQ-SECOND",
                       "externalId": "req-second", "projectName": "visible", "sourceStatus": "开发,联调",
                       "ownerName": "产品", "sourceModified": 1797004798000, "versions": None,
                       "departmentName":"通用中台事业群","departmentId":"platform","departmentRevision":1,"visibility":"department"}],
        })
        self.assertEqual(self.call(path + "&status=进行中")["total"], 1)
        self.assertEqual(self.call(path + "&status=进行中", client=self.admin)["total"], 1)
        self.call(path + "&projectId=hidden", expected=404)
        self.call(path + "&projectId=off", client=self.admin, expected=404)
        self.call(path + "&view=unknown", expected=400)

    def test_task_summary_versions_use_raw_then_extra_and_preserve_explicit_empty_lists(self):
        with self.app.app_context(), transaction():
            execute("UPDATE qd_workitem SET extra_fields_json=? WHERE category='Req'",
                    json.dumps({"native:versions": ["v1"], "private": "仅限详情"}))
            for key, raw in (("req-visible", {"versions": [{"name": "v2"}], "description": "仅限详情"}),
                             ("req-second", {"versions": []}), ("req-third", {"versions": None})):
                execute("UPDATE qd_workitem SET raw_fields_json=? WHERE id=?", json.dumps(raw), key)
        path = "/requirements?summary=true"
        self.assertNotIn("versions", self.call(path)["items"][0])
        page = self.call(path + "&includeVersions=true")
        self.assertEqual([i["versions"] for i in page["items"]], [["v1"], [], [{"name": "v2"}]])
        with self.app.app_context(), transaction():
            execute("UPDATE qd_workitem SET raw_fields_json='   ' WHERE id='req-visible'")
        self.assertEqual(self.call(path + "&includeVersions=true&status=进行中")["items"][0]["versions"], ["v1"])

    def test_requirement_filters_run_before_pagination(self):
        with self.app.app_context(), transaction():
            execute("""
                UPDATE qd_workitem SET planned_finish='2026-12-14', frontend_developer='张三', backend_developer='王五',
                    test_owner='李四' WHERE id='req-visible'
            """)
        page = self.call("/requirements?status=开发,联调&status=测试中&status=&page=2&pageSize=1")
        self.assertEqual(page["total"], 2)
        self.assertEqual(page["items"][0]["id"], "req-second")
        self.assertEqual(page["items"][0]["sourceModified"], 1797004798000)
        self.assertCountEqual(page["statusOptions"], ["进行中", "开发,联调", "测试中"])
        self.assertEqual(self.call("/requirements?status=开发,联调")["total"], 1)
        self.assertEqual(self.call("/requirements?q=req-seCoND")["total"], 1)
        page = self.call("/requirements?title=abc_10%25&owner=产品&frontendDeveloper=张&backendDeveloper=王"
                         "&testOwner=李&plannedFinishFrom=2026-12-14&plannedFinishTo=2026-12-14")
        self.assertEqual(page["items"][0]["plannedFinish"], "2026-12-14")
        self.assertEqual(self.call("/requirements?title=abc_11")["total"], 0)
        self.assertEqual(self.call("/requirements?plannedFinishFrom=2026-12-15")["total"], 0)
        self.call("/requirements?plannedFinishFrom=2026-02-30", expected=400)
        self.call("/requirements?plannedFinishFrom=2026-12-15&plannedFinishTo=2026-12-14", expected=400)

    def test_column_selection_is_scoped_by_account_project_and_view(self):
        with self.app.app_context(), transaction():
            field = {"key": "native:description", "label": "描述", "dataType": "TEXT", "listVisible": False}
            execute("INSERT INTO qd_requirement_field_config(project_id,workitem_type_id,fields_json,revision) "
                    "VALUES('visible','type',?,1)", json.dumps({"fields": [field]}))
            execute("UPDATE qd_workitem SET extra_fields_json=? WHERE id='req-visible'",
                    json.dumps({"native:description": "需求描述", "unconfigured": "ignored"}))
        path = "/requirements?projectId=visible&status=进行中"
        settings = "/requirements/columns?projectId=visible&view=follow"
        follow = path + "&view=follow"

        def visible(page):
            return [col["key"] for col in page["columns"] if col["visible"]]

        self.assertEqual(visible(self.call(follow)), FIXED)
        selected = ["native:description", *reversed(FIXED)]
        self.call(settings, {"visibleKeys": selected})
        page = self.call(follow)
        self.assertEqual(visible(page), selected)
        self.assertEqual(page["items"][0]["extraFields"], {"native:description": "需求描述"})
        self.assertEqual(visible(self.call(follow, client=self.admin)), FIXED)
        self.assertEqual(visible(self.call("/requirements?view=follow")), FIXED)
        self.assertEqual(self.call(path)["items"][0]["extraFields"], {})
        self.call(path + "&view=invalid", expected=400)
        self.call("/requirements/columns?projectId=hidden", {"visibleKeys": FIXED}, 404)
        for bad in (FIXED[1:], FIXED + ["invalid"], FIXED + ["subject"], [1]):
            self.call(settings, {"visibleKeys": bad}, 400)
        self.assertEqual(visible(self.call(follow)), selected)
        self.call(settings, {"visibleKeys": FIXED + ["serialNumber"]})
        self.call(settings, {"visibleKeys": None})
        self.assertEqual(visible(self.call(follow)), FIXED)

    def test_follow_query_validation_and_per_user_storage(self):
        path = "/requirements/follow-query?projectId=visible"
        empty = {"filters": None}
        expected = {"filters": {"q": "REQ", "status": ["开发,联调", "测试中"], "plannedFinishFrom": "2026-12-14"}}
        self.assertEqual(self.call(path), empty)
        self.call(path, {"filters": {"title": "临时查询"}})
        self.call(path, {"filters": {"q": " REQ ", "status": ["开发,联调", "测试中", "", "测试中"],
                                     "plannedFinishFrom": "2026-12-14"}})
        self.assertEqual(self.call(path), expected)
        self.assertEqual(self.call(path, client=self.admin), empty)
        self.assertEqual(self.call("/requirements/follow-query"), empty)
        self.call("/requirements/follow-query?projectId=hidden", expected=404)
        self.call("/requirements/follow-query?projectId=off", expected, 404)
        self.call(path, {}, 400)
        for bad in ({"projectId": "hidden"}, {"owner": []}, {"status": "scalar"}, {"status": [1]},
                    {"status": ["x" * 129]}, {"plannedFinishTo": "2026-02-30"}):
            self.call(path, {"filters": bad}, 400)
        self.assertEqual(self.call(path), expected)
        self.call(path, empty)
        self.assertEqual(self.call(path), empty)

    def test_defect_lists_and_both_directions_of_relations_enforce_project_access(self):
        page = self.call("/defects?pageSize=1")
        self.assertEqual(page["total"], 2)
        self.assertCountEqual(page["statusOptions"], ["处理中", "已解决"])
        self.assertEqual(page["items"][0]["id"], "bug-second")
        self.assertEqual(self.call("/defects?q=支付&status=处理中")["items"][0]["id"], "bug-visible")
        self.call("/defects?projectId=hidden", expected=404)
        defect = self.call("/defects/bug-visible")
        req, = defect["requirements"]
        self.assertEqual(req["id"], "req-visible")
        self.assertEqual(req["relationTypes"], ["ASSOCIATED", "SUB"])
        self.assertFalse(defect["rawFieldsAvailable"])
        self.assertEqual(defect["rawFields"], {})
        self.assertEqual(self.call("/workitems/task")["requirements"][0]["relationType"], "SUB")
        detail = self.call("/requirements/req-visible")
        self.assertEqual([target["id"] for target in detail["related"]], ["bug-visible", "task"])
        self.assertEqual(detail["related"][0]["relationTypes"], ["ASSOCIATED", "SUB"])
        for path in ("/requirements/req-hidden", "/defects/bug-hidden", "/workitems/bug-hidden",
                     "/defects/task", "/workitems/req-visible"):
            self.call(path, expected=404)

    def test_raw_snapshots_and_unavailable_relations_stay_in_authorized_details(self):
        snapshot = {"unknownObject": {"disabled": False, "count": 0}, "unset": None}
        with self.app.app_context(), transaction():
            execute("UPDATE qd_workitem SET raw_fields_json=?", json.dumps(snapshot))
            for kind, category, subject in (("ASSOCIATED", "Workitem", None), ("SUB", "Task", "不可读任务")):
                execute("""
                    INSERT INTO qd_unavailable_relation(requirement_id,target_external_id,relation_type,resource_type,
                                                        subject,error_code,synced_at)
                    VALUES('req-visible','blocked',?,?,?,'Operate.NoPermission',CURRENT_TIMESTAMP)
                """, kind, category, subject)
        for path in ("/workitems/task", "/requirements/req-visible", "/defects/bug-visible"):
            item = self.call(path)
            self.assertTrue(item["rawFieldsAvailable"])
            self.assertEqual(item["rawFields"], snapshot)
            self.assertFalse({"contentHash", "rawFieldsJson", "extraFieldsJson"} & item.keys())
        detail = self.call("/requirements/req-visible")
        self.assertEqual(detail["related"][0]["rawFields"], snapshot)
        self.assertTrue(detail["hasUnavailableRelations"])
        self.assertEqual(detail["unavailableRelations"], [])
        self.assertNotIn("不可读任务", json.dumps(detail, ensure_ascii=False))
        self.assertNotIn("blocked", json.dumps(detail))
        self.call("/workitems/blocked", expected=404)
        with self.app.app_context(), transaction():
            execute("UPDATE qd_source SET edition='REGION'")
        self.assertEqual(self.call("/requirements/req-visible")["sourceRequirementUrl"], "")

    def test_relation_snapshots_are_filtered_even_inside_versions_and_dynamic_fields(self):
        private = {"id": "bug-hidden", "subject": "不可读缺陷", "url": "https://private.invalid"}
        snapshot = {
            "subject": "可读标题", "parentId": "req-hidden", "parent_identifier": "req-hidden",
            "parentWorkItem": private, "childWorkItems": [private], "relations": [private],
            "versions": [{"name": "v2", "relatedItems": [private]}],
            "customFields": [{"fieldIdentifier": "parentId", "value": "req-hidden"},
                             {"fieldIdentifier": "ok", "value": {"text": "保留", "sub_tasks": [private]}}],
        }
        with self.app.app_context(), transaction():
            fields = [{"key": "native:" + name, "label": name, "dataType": "TEXT", "listVisible": True}
                      for name in ("parentId", "description")]
            execute("INSERT INTO qd_requirement_field_config(project_id,workitem_type_id,fields_json,revision) "
                    "VALUES('visible','type',?,1)", json.dumps({"fields": fields}))
            execute("UPDATE qd_workitem SET raw_fields_json=?,extra_fields_json=?", json.dumps(snapshot),
                    json.dumps({"native:parentId": "req-hidden",
                                "native:description": {"text": "保留", "associatedWorkItems": [private]}}))
        for path in ("/workitems/task", "/defects/bug-visible", "/requirements/req-visible",
                     "/requirements?includeVersions=true", "/requirements?summary=true&includeVersions=true"):
            result = self.call(path)
            for hidden in ("req-hidden", "bug-hidden", "不可读缺陷", "private.invalid", "parentId"):
                self.assertNotIn(hidden, json.dumps(result, ensure_ascii=False), path)
            if "items" in result:
                self.assertEqual(result["items"][0]["versions"], [{"name": "v2"}])
            else:
                self.assertEqual(result["rawFields"]["customFields"],
                                 [{"fieldIdentifier": "ok", "value": {"text": "保留"}}])
        detail = self.call("/requirements/req-visible")
        self.assertEqual(detail["extraFields"], {"native:description": {"text": "保留"}})
        self.assertEqual([item["id"] for item in detail["related"]], ["bug-visible", "task"])

    def test_public_workitem_keeps_project_name_without_private_source_metadata(self):
        with self.app.app_context(), transaction():
            execute("UPDATE qd_workitem SET department_id=NULL,raw_fields_json=? WHERE project_id='visible'",
                    json.dumps({"space": {"id": "external-visible"}, "spaceIdentifier": "external-visible",
                                "projectId": "external-visible", "description": "保留"}))
        detail = self.call("/requirements/req-visible")
        self.assertEqual(detail["projectId"], "visible")
        self.assertEqual(detail["rawFields"]["space"]["id"], "external-visible")
        self.assertIn("/project/external-visible/", detail["sourceRequirementUrl"])
        for path in ("/requirements/req-visible", "/workitems/task", "/defects/bug-visible",
                     "/requirements", "/defects"):
            public = self.reader.get("/api" + path).get_json()
            for hidden in ("external-visible", "projectId", "sourceId", "devops.aliyun.com"):
                self.assertNotIn(hidden, json.dumps(public), path)
            item = public["items"][0] if "items" in public else public
            self.assertEqual(item["projectName"], "visible")
            if "rawFields" in item:
                self.assertEqual(item["rawFields"], {"description": "保留"})

    def test_manual_projects_require_admin_and_do_not_move_items(self):
        def create(payload, expected, client=None):
            response = (client or self.admin).post("/api/projects", json=payload, headers={"X-CSRF-TOKEN": "token"})
            self.assertEqual(response.status_code, expected, response.json)
            return response.json

        data = dict(name="客户经营", code="crm_sales", departmentId="platform")
        create(data, 403, self.reader)
        create(dict(data, departmentId=""), 400)
        create(dict(data, code="N:1"), 400)
        created = create(data, 201)
        self.assertEqual(created["projectNumber"], "CRM_SALES")
        self.assertEqual(created["origin"], "manual")
        self.assertIsNone(created["syncedAt"])
        self.assertEqual(create(dict(data, code="crm_other"), 409)["code"], "PROJECT_NAME_EXISTS")
        self.assertEqual(create(dict(data, departmentId="industry", code="CRM_SALES"), 409)["code"], "PROJECT_CODE_EXISTS")
        create(dict(data, departmentId="industry", code="SALES_2"), 201)
        self.assertEqual(self.call("/projects?q=经营")["total"], 1)
        self.assertIn(created["id"], [p["id"] for p in self.call("/projects/options")["items"]])
        move = dict(departmentId="industry",name="测试项目",revision=1)
        self.call("/projects/visible", move, 403)
        result = self.call("/projects/visible", move, client=self.admin)
        self.assertEqual(result["revision"], 2)
        self.call("/projects/visible", move, 409, self.admin)
        self.call("/projects/visible", dict(move,code="changed"), 400, self.admin)
        self.call("/requirements?projectId=visible", expected=404)
        self.assertEqual(self.call("/requirements/req-visible")["departmentId"], "platform")

    def test_public_workitem_with_private_relations_and_explicit_confirmation(self):
        path = "/workitems/req-visible/department"
        body = dict(departmentId=None, departmentRevision=1)
        self.call(path, body, 403)
        self.call(path, {"departmentRevision":1}, 400, self.admin)
        self.call(path, dict(body,departmentId=""), 400, self.admin)
        self.call(path, dict(body,departmentId="unknown"), 404, self.admin)
        self.assertEqual(self.call(path, body, 409, self.admin)["code"], "PUBLIC_CONFIRM_REQUIRED")
        result = self.call(path, dict(body,confirmPublic=True), client=self.admin)
        self.assertEqual((result["departmentRevision"],result["visibility"]), (2,"public"))
        self.call(path, dict(body,confirmPublic=True), 409, self.admin)
        self.call("/requirements?departmentId=industry",expected=404)
        self.call("/requirements?departmentId=platform&departmentId=industry",expected=400)
        with self.app.app_context(), transaction():
            execute("DELETE FROM qd_user_department WHERE user_id='reader'")
        public = self.reader.get("/api/requirements/req-visible").json
        self.assertEqual(public["visibility"],"public")
        self.assertEqual(public["related"],[])
        self.assertEqual(self.reader.get("/api/requirements?summary=true").json["total"],1)
        self.assertEqual(self.reader.get("/api/defects").json["total"],0)
        self.assertEqual(self.reader.get("/api/projects/options").json["total"],0)
        self.assertEqual(self.reader.get("/api/workitems/task").status_code,404)
        self.call(path, dict(departmentId="industry", departmentRevision=2), client=self.admin)
        self.assertEqual(self.reader.get("/api/requirements/req-visible").status_code,404)
        self.assertEqual(self.call("/defects/bug-visible",client=self.admin)["requirements"],[])
        self.assertEqual(self.call("/requirements/req-visible?departmentId=industry",client=self.admin)["departmentName"],
                         "行业应用事业群")

    def test_empty_department_and_reassignment_never_change_project_grants(self):
        for key, path in (("task","workitems/task"), ("bug-visible","defects/bug-visible")):
            body = dict(departmentId=None,departmentRevision=1,confirmPublic=True)
            self.call("/workitems/"+key+"/department",body,client=self.admin)
            item = self.reader.get("/api/"+path).json
            self.assertIsNone(item["departmentId"])
            self.assertEqual(item["requirements"],[])
        self.assertEqual(self.call("/projects?q=ABC")["total"], 1)
        self.assertEqual(self.reader.get("/api/defects").json["statusOptions"], ["处理中"])
