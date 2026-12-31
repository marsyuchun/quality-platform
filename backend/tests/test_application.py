"""The app exposes an independent API and never depends on a configured business DB in tests."""
import platform

from qa_diamond import create_app
from qa_diamond.db import is_mysql, one


def test_service_info_and_initial_account(tmp_path, monkeypatch):
    monkeypatch.setenv("QA_DB_MODE", "database")
    monkeypatch.setenv("QA_RUNTIME_DIR", "/unused")
    monkeypatch.setenv("QA_ADMIN_USERNAME", "unused")
    app = create_app({"TESTING": True, "RUNTIME_DIR": tmp_path, "ADMIN_DISPLAY_NAME": "示例管理员"})
    client = app.test_client()
    assert client.get("/").status_code == 404
    assert client.get("/api/health").json["status"] == "UP"
    assert client.get("/actuator/health").json["status"] == "UP"
    info = client.get("/api/system/info").json
    assert info["pythonVersion"] == platform.python_version()
    with app.app_context():
        assert info["databaseEnabled"] == is_mysql()
        assert one("SELECT username,display_name FROM qd_user") == {"username": "admin", "display_name": "示例管理员"}
