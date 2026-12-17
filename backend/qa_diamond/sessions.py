"""Opaque session IDs. Only a digest is stored alongside the server-side session."""

import hashlib
import json
import secrets
from contextlib import contextmanager

import pymysql
from flask import g, request
from flask.sessions import SessionInterface, SessionMixin
from werkzeug.datastructures import CallbackDict

from .db import Problem, execute, now, one, timed_db_operation, transaction


@contextmanager
def session_operation(stage):
    try:
        with timed_db_operation(stage):
            yield
    except (pymysql.OperationalError, pymysql.InterfaceError):
        g.db_failed = True
        raise Problem(503, "暂时无法验证登录状态，请稍后重试", "SESSION_UNAVAILABLE") from None


def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


class DatabaseSession(CallbackDict, SessionMixin):
    def __init__(self, values=None, token=None):
        super().__init__(values, on_update=lambda data: setattr(data, "modified", True))
        self.token = token
        self.modified = False
        self.rotate = False

    def clear(self):
        super().clear()
        self.rotate = True


class SessionStore(SessionInterface):
    def open_session(self, app, request):
        token = request.cookies.get(self.get_cookie_name(app))
        if token:
            try:
                with session_operation("session_lookup"):
                    record = one("SELECT data_json FROM qd_session WHERE token_hash=? AND expires_at>?",
                                 _digest(token), now())
            except Problem as error:
                # Flask opens the session before dispatch and its error handlers.
                # Fail closed in authorize(), without saving an empty session.
                g.session_error = error
                return None
            if record:
                return DatabaseSession(json.loads(record["data_json"]), token)
        return DatabaseSession()

    def save_session(self, app, session, response):
        token = session.token
        if not token and not session:
            return
        response.vary.add("Cookie")
        expires = now() + app.permanent_session_lifetime
        renewal = bool(token and session) and not session.rotate and not session.modified
        if response.status_code >= 500:
            return
        try:
            if renewal:
                # Never recreate a token revoked by another request.
                with session_operation("session_renew"):
                    execute("UPDATE qd_session SET expires_at=? WHERE token_hash=?", expires, _digest(token))
            else:
                with session_operation("session_save"):
                    self._persist(app, session, response, expires)
        except Problem as error:
            # Raising here would make Flask finalize a second time. Preserve
            # denials and completed business operations if only the touch failed.
            app.logger.warning("Session persistence failed during %s", "renewal" if renewal else "save")
            if response.status_code >= 400 or (renewal and request.endpoint != "auth.me"):
                return
            response.status_code = error.status
            response.content_type = "application/json"
            response.set_data(app.json.dumps({"code": error.code, "message": error.message}))

    def _persist(self, app, session, response, expires):
        name = self.get_cookie_name(app)
        path = self.get_cookie_path(app)
        token = session.token
        with transaction():
            if token and (session.rotate or not session):
                execute("DELETE FROM qd_session WHERE token_hash=?", _digest(token))
                token = None
            if token:
                execute("UPDATE qd_session SET data_json=?,expires_at=? WHERE token_hash=?",
                        json.dumps(session), expires, _digest(token))
                return
            if session:
                token = secrets.token_urlsafe(32)
                execute("DELETE FROM qd_session WHERE expires_at<=?", now())
                execute("INSERT INTO qd_session(token_hash,data_json,expires_at) VALUES(?,?,?)",
                        _digest(token), json.dumps(session), expires)
        if not session:
            response.delete_cookie(name, path=path)
            return
        response.set_cookie(name, token, httponly=True, secure=self.get_cookie_secure(app),
                            samesite="Lax", path=path)
