import json
import tempfile
import unittest
from datetime import datetime, timedelta

from qa_diamond import create_app
from qa_diamond.db import execute, one, transaction


class RunHistoryTests(unittest.TestCase):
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
            for project in ("a", "b", "secret"):
                execute("""
                    INSERT INTO qd_project(id,source_id,external_id,name,code,source_status,synced_at)
                    VALUES(?,'src',?,?,?,'',CURRENT_TIMESTAMP)
                """, project, project, project, project)
                if project != "secret":
                    execute("INSERT INTO qd_user_project(user_id,project_id) VALUES('reader',?)", project)
            execute("""
                INSERT INTO qd_job(id,name,kind,sync_mode,selected_projects,cron_expression,enabled,updated_at)
                VALUES('sync','历史任务','REQUIREMENT','FULL','[]','',FALSE,CURRENT_TIMESTAMP)
            """)
            start = datetime(2026, 12, 11, 23, 59, 58)
            for run, started, status in (
                ("mixed", start, "PARTIAL_FAILED"),
                ("private", start + timedelta(seconds=1), "FAILED"),
                ("old", start - timedelta(days=1), "SUCCESS"),
            ):
                execute("""
                    INSERT INTO qd_run(id,batch_id,job_id,trigger_type,status,config_snapshot,scope_snapshot,
                                       started_at,message,failed_count,read_count)
                    VALUES(?,'batch','sync','MANUAL',?,?,?,?, 'secret message',4,100)
                """, run, status, json.dumps({"syncMode": "FULL"}), json.dumps([{"name": "secret"}]), started)
            for run, project, status, count, failed in (
                ("mixed", "a", "SUCCESS", 2, 0), ("mixed", "b", "SUCCESS", 5, 0),
                ("mixed", "secret", "FAILED", 93, 4), ("private", "secret", "FAILED", 10, 2),
                ("old", "b", "SUCCESS", 3, 0),
            ):
                execute("""
                    INSERT INTO qd_run_project(id,run_id,project_id,project_name,status,strategy,message,read_count,
                                               failed_count,baseline)
                    VALUES(?,?,?,?,?,'FULL','',?,?,TRUE)
                """, run + project, run, project, project, status, count, failed)
            for index, project in enumerate(("a", "secret", None, "b")):
                execute("""
                    INSERT INTO qd_run_log(id,run_id,project_id,logged_at,level_code,message)
                    VALUES(?,'mixed',?,?,'INFO',?)
                """, str(index), project, start + timedelta(seconds=index), project or "global")
        self.reader = self.client("reader")
        self.admin = self.client("admin")

    def client(self, username):
        with self.app.app_context():
            user = one("SELECT id,auth_version FROM qd_user WHERE username=?", username)
        client = self.app.test_client()
        with client.session_transaction() as session:
            session.update(user_id=user["id"], auth_version=user["auth_version"], csrf="token")
        return client

    def history(self, suffix, expected=200, client=None):
        response = (client or self.reader).get("/api/runs" + suffix)
        self.assertEqual(response.status_code, expected, suffix)
        return response.get_json()

    def test_retired_history_is_admin_only_even_with_legacy_grants(self):
        for path in ("?jobId=sync", "/mixed", "/mixed/logs", "/private", "/private/logs"):
            self.history(path, 403)
        self.history("?jobId=sync", 401, self.app.test_client())

    def test_admin_history_filters_details_and_logs(self):
        self.history("", 400, self.admin)
        self.history("?jobId=sync&page=bad", 400, self.admin)
        self.history("/missing", 404, self.admin)
        page = self.history("?jobId=sync&pageSize=1", client=self.admin)
        self.assertEqual(page["total"], 3)
        self.assertEqual(page["items"][0]["id"], "private")
        self.assertEqual(self.history("?jobId=sync&status=SUCCESS", client=self.admin)["items"][0]["id"], "old")
        detail = self.history("/mixed?projectPage=2&pageSize=1", client=self.admin)
        self.assertEqual(detail["readCount"], 100)
        self.assertEqual(detail["status"], "PARTIAL_FAILED")
        self.assertEqual(detail["projects"]["total"], 3)
        self.assertEqual(len(detail["projects"]["items"]), 1)
        self.assertEqual(detail["configSnapshot"], {"syncMode": "FULL"})
        self.assertEqual(detail["scopeSnapshot"], [{"name": "secret"}])
        self.assertEqual(self.history("/mixed/logs", client=self.admin)["total"], 4)
        for action in ("retry", "cancel"):
            response = self.admin.post("/api/runs/mixed/" + action, headers={"X-CSRF-TOKEN": "token"})
            self.assertEqual(response.status_code, 404)
