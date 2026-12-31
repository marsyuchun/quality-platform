from datetime import timedelta
from pathlib import Path
import json
import platform

from flask import Flask, jsonify
from werkzeug.exceptions import HTTPException

from . import auth, automation, db, evaluation, feishu, projects, runs, system
from .database_policy import check_local_preview
from .queries import prepare_query
from .runtime_config import load_settings
from .sessions import SessionStore


BASE = Path(__file__).resolve().parents[1]


def _mysql_config(env=None):
    if env is None:
        env = load_settings()
    missing = [key for key in ("QA_DB_HOST", "QA_DB_NAME", "QA_DB_USER", "QA_DB_PASSWORD") if not env.get(key)]
    if missing:
        raise RuntimeError("请在根目录 .env 或进程环境中配置 " + "、".join(missing))
    port = env.get("QA_DB_PORT") or "3306"
    if not port.isdecimal() or len(port) > 5 or not 1 <= int(port) <= 65535:
        raise RuntimeError("QA_DB_PORT 必须是有效端口")
    return dict(host=env["QA_DB_HOST"], port=int(port), database=env["QA_DB_NAME"],
                user=env["QA_DB_USER"], password=env["QA_DB_PASSWORD"], charset="utf8mb4", connect_timeout=10)


def create_app(config=None):
    app = Flask(__name__, static_folder=None)
    app.json.ensure_ascii = False
    # An isolated test configuration must not inherit production credentials or database settings.
    config = config or {}
    env = {} if config.get("TESTING") else load_settings()
    app.config.from_mapping(
        BACKEND_HOST=env.get("BACKEND_HOST", "127.0.0.1"),
        BACKEND_PORT=int(env.get("BACKEND_PORT", "9090")),
        DB_MODE="local" if config.get("TESTING") else env.get("QA_DB_MODE", "database"),
        RUNTIME_DIR=env.get("QA_RUNTIME_DIR", str(BASE.parent / ".runtime")),
        ADMIN_USERNAME=env.get("QA_ADMIN_USERNAME", "admin"),
        ADMIN_DISPLAY_NAME=env.get("QA_ADMIN_DISPLAY_NAME", "系统管理员"),
        ADMIN_PASSWORD=env.get("QA_ADMIN_PASSWORD", ""),
        ENCRYPTION_KEY=env.get("QA_ENCRYPTION_KEY", ""),
        SESSION_COOKIE_NAME="qd_session",
        SESSION_COOKIE_SECURE=env.get("SESSION_COOKIE_SECURE", "").lower() == "true",
        PERMANENT_SESSION_LIFETIME=timedelta(minutes=30),
    )
    app.config.update(config)
    try:
        targets = json.loads(env.get("QA_EVAL_TARGETS_JSON") or "{}")
        if not isinstance(targets, dict):
            raise ValueError
    except ValueError:
        raise RuntimeError("请核对 QA_EVAL_TARGETS_JSON 的配置格式") from None
    app.config.setdefault("EVAL_TARGETS", targets)
    if app.testing and "RUNTIME_DIR" not in config:
        from tempfile import TemporaryDirectory
        app.extensions["runtime"] = TemporaryDirectory(prefix="qa-diamond-")
        app.config["RUNTIME_DIR"] = app.extensions["runtime"].name
    if app.config["DB_MODE"] not in {"local", "database"}:
        raise RuntimeError("QA_DB_MODE 仅支持 local 或 database")
    if not app.testing and app.config["DB_MODE"] == "local":
        check_local_preview(app.config["RUNTIME_DIR"])
    if app.config["DB_MODE"] == "database" and not app.config.get("MYSQL"):
        if app.testing:
            raise ValueError("MySQL 测试必须显式提供独立连接")
        app.config["MYSQL"] = _mysql_config(env)

    app.session_interface = SessionStore()
    app.teardown_appcontext(db.close_connection)
    for module in (auth, system, projects, runs, feishu, automation):
        app.register_blueprint(module.bp, url_prefix="/api")
    app.register_blueprint(evaluation.bp, url_prefix="/api/agent-eval")

    app.before_request(prepare_query)

    @app.get("/api/health")
    def health():
        return {"status": "UP", "service": "qa-diamond-backend"}

    @app.get("/actuator/health")
    def readiness():
        db.one("SELECT 1")
        return {"status": "UP"}

    @app.get("/api/system/info")
    def info():
        return {"application": "QA Diamond", "version": "0.1.0",
                "pythonVersion": platform.python_version(), "profiles": [app.config["DB_MODE"]],
                "databaseEnabled": db.is_mysql()}

    @app.errorhandler(db.Problem)
    def problem(error):
        return jsonify(code=error.code, message=error.message), error.status

    @app.errorhandler(db.IntegrityError)
    def conflict(_error):
        return jsonify(code="CONFLICT", message="记录已存在，或当前状态不允许此操作"), 409

    @app.errorhandler(HTTPException)
    def http_error(error):
        code = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}.get(error.code, "INVALID_INPUT")
        message = {404: "接口不存在", 405: "接口不支持此操作"}.get(error.code, "请求参数无效")
        return jsonify(code=code, message=message), error.code

    @app.errorhandler(Exception)
    def unexpected(error):
        if app.testing:
            raise error
        app.logger.error("接口处理失败 %s", type(error).__name__)
        return jsonify(code="INTERNAL_ERROR", message="操作失败，请稍后重试"), 500

    with app.app_context():
        db.initialize()
        if app.config["SCHEMA_VERSION"] == "27":
            from .evaluation.dispatch import recover_interrupted
            recover_interrupted()
        auth.bootstrap()
        feishu.recover_exports()
    return app
