"""Agent evaluation API using portal sessions, CSRF and department authorization."""
from flask import Blueprint, g

from ..db import Problem, uid
from . import assets, catalog, execution
from .common import guard

bp = Blueprint('evaluation', __name__)
for module in (catalog, assets, execution):
    bp.register_blueprint(module.bp)


@bp.before_request
def schema():
    g.eval_request_id = uid()
    guard()


@bp.errorhandler(Problem)
def api_error(error):
    # Portal authentication and CSRF checks can fail before this blueprint's before_request.
    return dict(code=error.code, message=error.message, request_id=g.get('eval_request_id') or uid(),
                field_path=getattr(error, 'field_path', None)), error.status
