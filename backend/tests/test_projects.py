import json
import tempfile
import unittest
from unittest.mock import patch

from qa_diamond import create_app
from qa_diamond.db import execute, one, transaction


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
        response = (client or self.reader).open("/api" + path, method="GET" if body is None else "PUT",
                                                json=body, headers={"X-CSRF-TOKEN": "token"})
        self.assertEqual(response.status_code, expected, f"{path}: {response.get_data(as_text=True)}")
        return response.get_json()

    def test_directory_business_and_history_have_distinct_scopes(self):
        self.assertEqual(self.call("/projects")["items"], [
            {"projectNumber": "ABC", "syncedAt": 1796951287000},
            {"projectNumber": "external-off", "syncedAt": 1796951287000},
        ])
        self.assertEqual(self.call("/projects?q=TERnal-O")["total"], 1)
        self.assertEqual(self.call("/projects/options")["items"], [
            {"id": "visible", "name": "visible", "code": "ABC", "defaultEligible": False},
        ])
        self.call("/projects/options?scope=directory", expected=403)
        self.assertEqual(self.call("/projects/options?scope=directory", client=self.admin)["total"], 3)
        self.assertEqual(self.call("/projects/options?scope=business", client=self.admin)["total"], 2)
        self.assertEqual(self.call("/requirements?projectId=hidden")["statusOptions"], [])
        self.assertEqual(self.call("/requirements?projectId=off", client=self.admin)["total"], 0)
        self.assertEqual(self.call("/requirements/req-archived")["id"], "req-archived")
        self.assertEqual(self.call("/defects/bug-off")["id"], "bug-off")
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
                       "ownerName": "产品", "sourceModified": 1797004798000, "versions": None}],
        })
        self.assertEqual(self.call(path + "&status=进行中")["total"], 1)
        self.assertEqual(self.call(path + "&status=进行中", client=self.admin)["total"], 2)
        self.assertEqual(self.call(path + "&projectId=hidden")["statusOptions"], [])
        self.assertEqual(self.call(path + "&projectId=off", client=self.admin)["total"], 0)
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
        self.assertEqual(self.call("/defects?projectId=hidden")["total"], 0)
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
        denied, = detail["unavailableRelations"]
        self.assertTrue(denied["accessDenied"])
        self.assertEqual(denied["relationTypes"], ["ASSOCIATED", "SUB"])
        self.assertEqual(denied["subject"], "不可读任务")
        self.assertEqual(denied["category"], "Task")
        self.assertEqual(denied["sourceRequirementUrl"],
                         "https://devops.aliyun.com/projex/project/external-visible/req/req-visible")
        self.call("/workitems/blocked", expected=404)
        with self.app.app_context(), transaction():
            execute("UPDATE qd_source SET edition='REGION'")
        self.assertEqual(self.call("/requirements/req-visible")["sourceRequirementUrl"], "")
