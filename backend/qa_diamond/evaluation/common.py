"""Evaluation access boundaries, version lookup and transactional write helpers."""
import hashlib
import json
import re
from functools import wraps

from flask import current_app, g, request

from ..automation_shared import NOT_FOUND, authenticated_write, require_department
from ..automation_validation import request_body
from ..queries import is_read_request, query_params
from ..db import Problem, execute, for_update, now, one, transaction, uid

TEMPLATES = ('rule', 'scorecard')
RETIRED_SCOPE = ('projectId', 'project_id', 'projectName', 'project_name',
                 'businessLineId', 'business_line_id', 'businessLineName', 'business_line_name')


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), sort_keys=True, allow_nan=False)


def digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def text(value, label, limit=120):
    if not isinstance(value, str) or not 0 < len(value.strip()) <= limit or re.search(r'[\x00-\x1f\ud800-\udfff]', value):
        raise Problem(422, f'{label}必填，最长 {limit} 个字符，不能包含控制符')
    return value.strip()


def check_revision(row, data):
    if type(data.get('revision')) is not int or row['revision'] != data['revision']:
        raise Problem(409, '版本已变化，请刷新后重试')


def body():
    if not hasattr(g, 'eval_body'):
        if request.content_length and request.content_length > 6 * 1024 * 1024:
            raise Problem(413, '单次提交的数据超过 6 MB，请分批处理')
        g.eval_body = request_body(request.get_data() if request.is_json else b'{}')
        try:
            encode(g.eval_body).encode()
        except (ValueError, RecursionError):
            raise Problem(422, '不支持的 JSON 数据') from None
    return g.eval_body


def guard():
    if str(current_app.config['SCHEMA_VERSION']) != '27':
        raise Problem(503, '智能体评测需要数据库 V27', 'SCHEMA_UPGRADE_REQUIRED')


def _scope_id(key, data):
    values = query_params.getlist(key)
    if len(values) > 1 or (values and key in data and data[key] != values[0]):
        raise Problem(404, NOT_FOUND)
    if not values and key not in data:
        return None
    value = values[0] if values else data[key]
    if not isinstance(value, str) or not value or value.strip() != value or len(value) > 36:
        raise Problem(400, '无效的范围标识')
    return value


def department():
    data = {} if is_read_request() else body()
    if any(key in query_params or key in data for key in RETIRED_SCOPE):
        raise Problem(400, '评测归属参数已变更，请刷新后按部门操作')
    requested = _scope_id('departmentId', data)
    if not requested:
        raise Problem(400, '请选择所属部门')
    return require_department(requested)['id']


def insert(table, **fields):
    fields.setdefault('id', uid())
    execute(f"INSERT INTO {table} ({','.join(fields)}) VALUES ({','.join('?' for _ in fields)})", *fields.values())
    return fields['id']


def agent(department_id, agent_id, lock=False):
    sql = "SELECT * FROM qd_eval_agent WHERE id=? AND department_id=? AND enabled=1"
    row = one(for_update(sql) if lock else sql, text(agent_id, '智能体', 36), department_id)
    if not row or row['id'] != agent_id:
        raise Problem(404, NOT_FOUND)
    return row


def check_selected_agent(agent_id):
    selected = getattr(g, 'eval_agent_id', None)
    if agent_id and hasattr(g, 'eval_agent_id') and not selected:
        raise Problem(400, '请选择智能体')
    if selected and agent_id and selected != agent_id:
        raise Problem(404, NOT_FOUND)


def revision(department_id, rev_id, kind=None, agent_id=None, live=False, lock=False):
    sql = "SELECT * FROM qd_eval_revision WHERE id=? AND department_id=?"
    row = one(for_update(sql) if lock else sql, text(rev_id, '资产版本', 36), department_id)
    if (not row or row['id'] != rev_id or (kind and row['kind'] != kind)
            or (row['agent_id'] is None) != (row['kind'] in TEMPLATES)
            or (agent_id and row['agent_id'] not in (None, agent_id))):
        raise Problem(404, NOT_FOUND)
    check_selected_agent(row['agent_id'])
    if live and (row['stage'] != 'published' or (row['valid_until'] and row['valid_until'] <= now())):
        raise Problem(409, '依赖项尚未发布、已过期或已停用，请确认引用版本')
    row['body'] = json.loads(row['body_json'])
    return row


def action(department_id, action, target_kind, target_id, detail, agent_id=None, parent_id=None, state='done',
           *, dedup=None, fingerprint=None):
    return insert('qd_eval_action', department_id=department_id, agent_id=agent_id, actor_id=g.user['id'],
                  action=action, target_kind=target_kind, target_id=target_id, parent_id=parent_id,
                  dedup_key=dedup or digest(uid()), request_hash=fingerprint or digest(detail),
                  state=state, detail_json=encode(detail), created_at=now(), finished_at=now())


def replay_key(scope):
    key = request.headers.get('Idempotency-Key')
    if not key:
        return None
    return digest(['department', scope, g.user['id'], request.method, request.path, text(key, '幂等键', 128)])


def cached(key, payload):
    if key:
        a = one(for_update("SELECT * FROM qd_eval_action WHERE dedup_key=?"), key)
        if a:
            if a['request_hash'] != digest(payload):
                raise Problem(409, '相同幂等键不能提交不同请求')
            return json.loads(a['detail_json'])


def scoped(*, atomic=True, template=False):
    """Check the department and resource before looking up any idempotent response."""
    def decorator(fn):
        @wraps(fn)
        def route(**kwargs):
            writing = not is_read_request()
            with authenticated_write() if writing else transaction():
                department_id = department()
                g.eval_agent_id = _scope_id('agentId', body() if writing else {})
                if g.eval_agent_id:
                    agent(department_id, g.eval_agent_id, lock=writing and atomic)
                elif not (template or kwargs.get('kind') in TEMPLATES):
                    raise Problem(400, '请选择智能体')
                if atomic:
                    cacheable = writing and not request.path.endswith('/preview')
                    key = replay_key((department_id, g.eval_agent_id)) if cacheable else None
                    fingerprint = digest(body()) if key else None
                    old = cached(key, body()) if key else None
                    if old:
                        return old['result'], old['status']
                    result = fn(department_id, **kwargs)
                    if key:
                        data, status = result if isinstance(result, tuple) else (result, 200)
                        if isinstance(data, dict) and status < 300:
                            action(department_id, 'request', 'department', department_id,
                                   dict(result=data, status=status), g.eval_agent_id,
                                   dedup=key, fingerprint=fingerprint)
                    return result
            return fn(department_id, **kwargs)
        return route
    return decorator
