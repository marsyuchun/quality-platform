"""Exercise startup guards without connecting to a database or starting a service."""
import os
import sys
from inspect import unwrap
from unittest.mock import patch

import pytest

import qa_diamond
from qa_diamond.database_policy import MAIN_RUNTIME, check_local_preview


def test_root_env_supports_quoted_secrets_and_process_overrides(tmp_path):
    from qa_diamond.runtime_config import load_settings, launch_settings

    file = tmp_path / ".env"
    file.write_text("QA_DB_HOST=mysql.invalid\nQA_DB_PORT=3307\nQA_DB_NAME=example\nQA_DB_USER=tester\n"
                    "QA_DB_PASSWORD='test #$()=pass'\nQA_ADMIN_PASSWORD=private\nBACKEND_PORT=9999\n"
                    "VITE_API_BASE_URL=/api\nQA_ENCRYPTION_KEY=private\nQA_RUNTIME_DIR=\n", encoding="utf8")
    with patch.dict(os.environ, {"QA_DB_PORT": "3308", "BACKEND_PORT": "9998"}, clear=True):
        settings = load_settings(file)
        options = qa_diamond._mysql_config(settings)
        assert options["port"] == 3308 and options["password"] == "test #$()=pass"
        assert "QA_RUNTIME_DIR" not in settings
        assert launch_settings(settings) == {"BACKEND_PORT": "9998", "VITE_API_BASE_URL": "/api"}
        assert "QA_DB_PASSWORD" not in os.environ


def test_missing_database_settings_fail_without_legacy_fallback_or_values():
    with pytest.raises(RuntimeError, match="QA_DB_NAME") as error:
        qa_diamond._mysql_config({"QA_DB_HOST": "example.invalid", "QA_DB_PASSWORD": "private"})
    assert "private" not in str(error.value)


def test_db_unavailable_does_not_create_a_local_preview(monkeypatch, tmp_path):
    monkeypatch.delenv("QA_DB_MODE", raising=False)
    monkeypatch.setenv("QA_RUNTIME_DIR", str(tmp_path))
    # Check normal startup even when the optional container runner wraps the factory.
    with patch.object(qa_diamond, "_mysql_config", side_effect=RuntimeError("missing MySQL")), \
            patch.object(qa_diamond.db, "connection", side_effect=AssertionError("unexpected database access")):
        with pytest.raises(RuntimeError, match="missing MySQL"):
            unwrap(qa_diamond.create_app)()
    assert not list(tmp_path.iterdir())


def test_preview_requires_opt_in_and_independent_runtime(monkeypatch, tmp_path):
    monkeypatch.setenv("QA_DB_MODE", "local")
    monkeypatch.delenv("QA_ALLOW_LOCAL_DB", raising=False)
    with pytest.raises(ValueError, match="MySQL"):
        check_local_preview(tmp_path)
    monkeypatch.setenv("QA_ALLOW_LOCAL_DB", "1")
    for path in (MAIN_RUNTIME, "relative"):
        with pytest.raises(ValueError, match="QA_RUNTIME_DIR"):
            check_local_preview(path)
    check_local_preview(tmp_path)
    assert not list(tmp_path.iterdir())


def test_container_check_requires_explicit_flag():
    import check_mysql

    with patch.object(sys, "argv", ["check_mysql.py"]), patch.object(check_mysql, "temporary_mysql") as start:
        with pytest.raises(SystemExit) as stop:
            check_mysql.main()
        assert stop.value.code == 2
        start.assert_not_called()
