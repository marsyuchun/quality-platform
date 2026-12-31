"""Use Flask contexts and fake sockets only, never the configured database."""
from queue import Empty
import time
from unittest.mock import Mock, patch

from flask import Flask, Response
import pymysql
from pymysql.constants.SERVER_STATUS import SERVER_STATUS_AUTOCOMMIT, SERVER_STATUS_IN_TRANS
import pytest

from qa_diamond import db, sessions


def application():
    app = Flask(__name__)
    app.config.update(DB_MODE="database", MYSQL={"host": "test.invalid"})
    app.teardown_appcontext(db.close_connection)
    return app


@pytest.fixture
def connect(monkeypatch):
    factory = Mock(side_effect=lambda **kwargs: Mock(open=True, server_status=SERVER_STATUS_AUTOCOMMIT))
    monkeypatch.setattr(pymysql, "connect", factory)
    return factory


def test_exclusive_leases_and_reuse(connect):
    app = application()
    with app.app_context():
        first = db.connection()
        assert db.connection() is first
        with app.app_context():
            assert db.connection() is not first
    with app.app_context():
        assert db.connection() is first
    first.ping.assert_called_once_with(reconnect=False)
    assert connect.call_count == 2
    opts = connect.call_args.kwargs
    assert opts["host"] == "test.invalid" and opts["autocommit"] is True
    assert opts["init_command"] == "SET SESSION time_zone = '+08:00'"
    assert opts["cursorclass"] is pymysql.cursors.DictCursor


def test_apps_processes_and_testing_do_not_share_sockets(connect):
    app = application()
    with app.app_context():
        first = db.connection()
    with application().app_context():
        assert db.connection() is not first
    with patch.object(db.os, "getpid", return_value=-1), app.app_context():
        assert db.connection() is not first
    app.testing = True
    with app.app_context():
        isolated = db.connection()
        assert isolated is not first
    isolated.close.assert_called_once()
    first.ping.assert_not_called()


def test_server_expired_connection_replaced_before_use(connect):
    app = application()
    with app.app_context():
        stale = db.connection()
        stale.ping.side_effect = pymysql.OperationalError(2006, "disconnected")
    with app.app_context():
        assert db.connection() is not stale
    stale.ping.assert_called_once_with(reconnect=False)
    stale.close.assert_called_once()
    assert connect.call_count == 2


def test_long_idle_connection_replaced_without_waiting_for_ping(connect, monkeypatch):
    pool = db._MySQLPool({"host": "test.invalid"})
    old = pool.acquire()
    pool.release(old, False)
    later = time.monotonic() + 300
    monkeypatch.setattr(time, "monotonic", lambda: later)
    replacement = pool.acquire()
    assert replacement is not old
    old.ping.assert_not_called()
    old.close.assert_called_once()
    pool.release(replacement, False)
    assert pool.slots.full()


def test_stalled_ping_and_new_connection_have_bounded_waits(connect):
    app = application()
    with app.test_request_context("/api/auth/me?summary=true"):
        old = db.connection()
        old.ping.side_effect = pymysql.OperationalError(2013, "timeout")
    with app.test_request_context("/api/auth/me?summary=true"):
        assert db.connection() is not old
    # Both sockets need bounded I/O. TCP connect_timeout alone does not cover COM_PING.
    for call in connect.call_args_list:
        limits = call.kwargs
        assert 0 < limits.get("write_timeout", 0) < 10
        assert 0 < limits.get("read_timeout", 0) < 10
        assert 2 * limits["read_timeout"] + limits.get("connect_timeout", 10) < 20


def test_failed_replacement_does_not_exhaust_pool(connect):
    pool = db._MySQLPool({"host": "test.invalid"})
    old = pool.acquire()
    pool.release(old, False)
    old.ping.side_effect = pymysql.OperationalError(2013, "timeout")
    connect.side_effect = pymysql.OperationalError(2003, "unavailable")
    with pytest.raises(pymysql.OperationalError):
        pool.acquire()
    assert pool.slots.full()
    old.close.assert_called_once()


def test_refresh_has_bounded_io_without_shortening_export_queries(connect):
    app = application()
    with app.app_context():
        normal = db.connection()
        normal_read = connect.call_args.kwargs["read_timeout"]
    with app.test_request_context("/api/auth/me?summary=true"):
        quick = db.connection()
        assert quick is not normal
        assert 0 < connect.call_args.kwargs["read_timeout"] < 10 < normal_read
    with app.test_request_context("/api/reports"):
        assert db.connection() is normal
    with app.test_request_context("/api/auth/me"):
        assert db.connection() is quick


def test_broken_connection_does_not_mask_commit_failure(connect):
    app = application()
    with app.app_context():
        handle = db.connection()
        handle.commit.side_effect = pymysql.OperationalError(2013, "commit lost")
        handle.rollback.side_effect = pymysql.InterfaceError(0, "closed")
        with pytest.raises(pymysql.OperationalError, match="commit lost"), db.transaction():
            handle.open = False
        handle.rollback.assert_not_called()


def test_failed_connection_returns_slot(connect):
    pool = db._MySQLPool({"host": "test.invalid"})
    connect.side_effect = pymysql.OperationalError(2003, "unavailable")
    with pytest.raises(pymysql.OperationalError):
        pool.acquire()
    assert pool.slots.qsize() == pool.slots.maxsize


def test_saturation_never_opens_an_extra_connection(connect):
    pool = db._MySQLPool({"host": "test.invalid"})
    leased = [pool.acquire() for _ in range(pool.slots.maxsize)]
    assert pool.slots.empty()
    with patch.object(pool.slots, "get", side_effect=Empty), pytest.raises(pymysql.OperationalError):
        pool.acquire()
    assert connect.call_count == len(leased) == len(set(leased))
    for connection in leased:
        pool.release(connection, False)
    assert pool.slots.full()


def test_no_retry_or_reuse_after_caught_query_failure(connect):
    app = application()
    with app.app_context():
        failed = db.connection()
        cursor = failed.cursor.return_value
        cursor.execute.side_effect = pymysql.OperationalError(2013, "connection lost")
        with pytest.raises(pymysql.OperationalError):
            db.execute("UPDATE example SET value=?", 1)
        cursor.execute.assert_called_once_with("UPDATE example SET value=%s", (1,))
    failed.close.assert_called_once()
    connect.assert_called_once()
    with app.app_context():
        assert db.connection() is not failed


def test_rollback_and_unfinished_transaction_never_leak(connect):
    app = application()
    with app.app_context():
        with pytest.raises(ValueError), db.transaction():
            first = db.connection()
            raise ValueError()
        first.rollback.assert_called_once()
    first.close.assert_called_once()
    with app.app_context():
        dirty = db.connection()
        dirty.server_status |= SERVER_STATUS_IN_TRANS
    dirty.close.assert_called_once()
    with app.app_context():
        assert db.connection() is not dirty


def test_read_only_session_renews_by_one_update_even_when_revoked(connect):
    app = application()
    with app.app_context():
        handle = db.connection()
        cursor = handle.cursor.return_value
        cursor.rowcount = 0
        response = Response()
        session = sessions.DatabaseSession({"user_id": "abc"}, token="old")
        sessions.SessionStore().save_session(app, session, response)
        handle.begin.assert_not_called()
        handle.commit.assert_not_called()
        cursor.execute.assert_called_once()
        assert cursor.execute.call_args.args[0] == "UPDATE qd_session SET expires_at=%s WHERE token_hash=%s"
        assert "Set-Cookie" not in response.headers
