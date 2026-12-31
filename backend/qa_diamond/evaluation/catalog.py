"""Department-owned agent catalog, immutable build numbers and department-wide access."""
import json
import re

from flask import Blueprint, g

from ..automation_shared import NOT_FOUND, authenticated_write
from ..queries import query_params, query_route
from ..db import IntegrityError, Problem, camel, execute, now, one, rows, transaction
from .common import (action, agent, body, cached, check_revision, department, digest, encode,
                     insert, replay_key, text)

bp = Blueprint('catalog', __name__)


@bp.route('/projects', methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE'], strict_slashes=False)
@bp.route('/projects/<path:retired>', methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE'])
def retired_project(retired=None):
    raise Problem(410, '评测项目及成员授权已取消，请刷新页面后按部门操作', 'EVAL_PROJECT_RETIRED')


@bp.route('/business-lines', methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE'], strict_slashes=False)
@bp.route('/business-lines/<path:retired>', methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE'])
def retired_scope(retired=None):
    raise Problem(410, '评测路径已变更，请刷新后从当前部门进入', 'EVAL_SCOPE_RETIRED')


def _version(v):
    if not isinstance(v, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._+-]{0,63}', v.strip()):
        raise Problem(422, '版本号为 1 至 64 位字母、数字或 . _ + -，首位须为字母或数字')
    return v.strip()


def _new_revision(dep, aid, kind, title, data, number=1, stage='draft'):
    return insert('qd_eval_revision', department_id=dep, agent_id=aid, kind=kind, asset_key=aid+':default',
                  title=title, body_json=encode(data), version_no=number, stage=stage, schema_version='1',
                  content_hash=digest(data), created_by=g.user['id'], created_at=now(), updated_at=now())


def _build(dep, aid, value, old=None, reason=''):
    previous = json.loads(old['body_json'])['versionNo'] if old else None
    if old:
        execute("UPDATE qd_eval_revision SET stage='archived',revision=revision+1 WHERE id=?", old['id'])
    data = dict(versionNo=value, previousVersionNo=previous, reason=reason)
    rid = _new_revision(dep, aid, 'build', value, data, old['version_no']+1 if old else 1, 'published')
    action(dep, 'version', 'build', rid, data, aid)
    return rid


def _agents(dep, identifier=None):
    sql = """SELECT a.id,a.department_id,a.agent_key,a.name,a.owner_id,a.enabled,a.revision,
               a.created_at,a.updated_at,u.display_name AS owner_name,
               v.id AS version_revision_id,v.title AS version_no,
               e.body_json AS access_json,e.stage AS environment_stage
             FROM qd_eval_agent a JOIN qd_user u ON u.id=a.owner_id
             LEFT JOIN qd_eval_revision v ON v.agent_id=a.id AND v.department_id=a.department_id AND v.kind='build' AND v.stage='published'
             LEFT JOIN qd_eval_revision e ON e.id=(SELECT r.id FROM qd_eval_revision r
                  WHERE r.agent_id=a.id AND r.department_id=a.department_id AND r.kind='environment' AND r.stage NOT IN ('retired','archived')
                  ORDER BY (r.stage='published') DESC,r.created_at DESC,r.version_no DESC LIMIT 1)
             WHERE a.department_id=? AND a.enabled=1"""
    args = [dep]
    if identifier:
        sql += ' AND a.id=?'
        args.append(identifier)
    items = []
    keyword = '' if identifier else query_params.get('keyword', '').strip().casefold()
    for row in rows(sql+' ORDER BY a.created_at DESC,a.id', *args):
        if keyword not in (row['name']+' '+row['agent_key']).casefold():
            continue
        info = json.loads(row.pop('access_json') or '{}')
        items.append(dict(camel(row), accessMode=info.get('accessMode'), responseMode=info.get('responseMode'),
                          configured=row['environment_stage']=='published'))
    if identifier:
        if not items or items[0]['id'] != identifier:
            raise Problem(404, NOT_FOUND)
        return items[0]
    return dict(items=items, total=len(items))


@query_route(bp, '/agents', "departmentId keyword")
def list_agents():
    with transaction():
        return _agents(department())


@query_route(bp, '/agents/<identifier>', "departmentId")
def agent_detail(identifier):
    with transaction():
        return _agents(department(), identifier)


@bp.post('/agents')
def new_agent():
    data = body()
    if data.keys() - {'departmentId', 'agentKey', 'name', 'versionNo', 'accessMode', 'responseMode'}:
        raise Problem(400, '仅支持智能体基础档案字段，请刷新后重试')
    mode, response = data.get('accessMode'), data.get('responseMode') or None
    if mode not in ('http','page','import') or (response and (mode != 'http' or response not in ('json','sse'))):
        raise Problem(422, '请选择有效的接入方式和响应格式')
    key, name = text(data.get('agentKey'), '智能体标识', 80), text(data.get('name'), '名称')
    if not re.fullmatch('[a-z][a-z0-9-]{1,79}', key):
        raise Problem(422, '智能体标识以小写字母开头，包含 2 至 80 位小写字母、数字或短横线')
    version = _version(data['versionNo']) if data.get('versionNo') not in (None, '') else None
    with authenticated_write():
        dep = department()
        idem = replay_key(dep)
        replay = cached(idem, data)
        if replay:
            return _agents(dep, replay['id']), 201
        try:
            aid = insert('qd_eval_agent', department_id=dep, agent_key=key, name=name, owner_id=g.user['id'],
                         created_at=now(), updated_at=now())
        except IntegrityError as exc:
            raise Problem(409, '该部门下已存在同一智能体标识', 'AGENT_KEY_EXISTS') from exc
        if version:
            _build(dep, aid, version)
        _new_revision(dep, aid, 'environment', '默认环境', dict(accessMode=mode, responseMode=response))
        action(dep, 'create_agent', 'agent', aid, dict(id=aid), aid, dedup=idem, fingerprint=digest(data))
        return _agents(dep, aid), 201


@query_route(bp, '/agents/<identifier>/versions', "departmentId")
def history(identifier):
    with transaction():
        dep = department()
        agent(dep, identifier)
        items = []
        for r in rows("""SELECT r.id,r.title AS version_no,r.version_no AS sequence,r.stage,r.body_json,
                         r.created_by,u.display_name AS creator_name,r.created_at,
                         (SELECT COUNT(*) FROM qd_eval_batch b WHERE b.build_revision_id=r.id) AS batch_count
                         FROM qd_eval_revision r JOIN qd_user u ON r.created_by=u.id
                         WHERE r.department_id=? AND r.agent_id=? AND r.kind='build' ORDER BY r.version_no DESC""", dep, identifier):
            data = json.loads(r.pop('body_json'))
            items.append(dict(camel(r), **data, current=r['stage']=='published', versionRevisionId=r['id']))
        return dict(items=items, total=len(items))


@bp.put('/agents/<identifier>/version')
def change_version(identifier):
    data = body()
    number = _version(data.get('versionNo'))
    reason = text(data['reason'], '版本说明', 500) if data.get('reason') else ''
    with authenticated_write():
        dep = department()
        row = agent(dep, identifier, lock=True)
        key = replay_key((dep, identifier))
        prior = cached(key, data)
        if prior:
            prior.pop('roles', None)  # Receipts saved before the department-only API.
            return prior
        check_revision(row, data)
        old = one("SELECT * FROM qd_eval_revision WHERE department_id=? AND agent_id=? AND kind='build' AND stage='published'", dep, identifier)
        changed = not old or old['title'] != number
        if changed:
            _build(dep, identifier, number, old, reason)
            execute("UPDATE qd_eval_agent SET revision=revision+1,updated_at=? WHERE id=?", now(), identifier)
        result = _agents(dep, identifier)
        result['affectedBatches'] = [b['id'] for b in rows("""SELECT id FROM qd_eval_batch WHERE agent_id=?
            AND mode='online' AND started_at IS NULL AND ended_at IS NULL""", identifier)] if changed else []
        if key:
            action(dep, 'build_request', 'agent', identifier, result, identifier, dedup=key, fingerprint=digest(data))
        return result
