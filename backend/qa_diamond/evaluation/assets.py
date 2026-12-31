"""Revisioned evaluation assets. Agent-owned assets and department-wide templates."""
import json
from copy import deepcopy

from flask import Blueprint, g

from ..queries import ASSET_FILTERS, EVAL_SCOPE, query_params, query_route
from ..db import IntegrityError, Problem, camel, execute, now, one, rows, uid
from .common import (RETIRED_SCOPE, TEMPLATES, action, agent, body, check_revision, digest, encode, insert,
                     revision, scoped, text)
from .validation import (KINDS, checks, compatible, dimensions, ensure, expiry,
                         high_water, items, strings, validate_asset)

bp = Blueprint('assets', __name__)


def _case_body(department_id, target, obj):
    ensure(isinstance(obj, dict), '用例正文须为对象')
    ensure(obj.get('agent_id') in (None, target['id'], target['agent_key']), '用例来源智能体与所选智能体不一致')
    for key in RETIRED_SCOPE:
        ensure(key not in obj, '请移除旧归属字段后重新导入', key)
    ensure('departmentId' not in obj, '请使用用例规范中的 department_id', 'departmentId')
    ensure(obj.get('department_id', department_id) == department_id, '用例部门与所选部门不一致', 'department_id')
    return dict(obj, department_id=department_id)


def _key(kind, aid, obj, hint=None):
    if kind=='case':
        value = obj.get('case_id')
    elif kind=='fixture':
        value = obj.get('fixtureId')
    elif kind=='identity':
        value = digest([obj.get('fixtureRevisionId'),text(obj.get('alias'),'别名').casefold()])
    elif kind=='acl':
        value = obj.get('identityRevisionId')
    else:
        value = hint or uid()
    return (aid or 'department')+':'+text(value, '资产标识', 120)


def _kind(kind):
    if kind not in KINDS:
        raise Problem(404, '资产类型不存在')


def _raw(row):
    return row.get('body') or json.loads(row['body_json'])


def _last(row):
    if row['kind']!='case':
        return 0
    records = rows("""SELECT detail_json FROM qd_eval_action WHERE target_kind='revision'
                      AND target_id=? AND action='check_sequence'""", row['id'])
    return max([high_water(_raw(row)), *(json.loads(r['detail_json'])['last'] for r in records)])


def _dto(row, detail=False, metadata=None):
    _kind(row['kind'])
    out = camel({k:v for k,v in row.items() if k not in ('body','body_json')})
    out['body'] = dict(_raw(row))
    if row['kind'] == 'case':
        for key in RETIRED_SCOPE:
            out['body'].pop(key, None)
        out['body']['department_id'] = row['department_id']
    if 'creatorName' not in out:
        out['creatorName'] = one('SELECT display_name FROM qd_user WHERE id=?', row['created_by'])['display_name']
    if metadata is None:
        metadata = _metadata([row])
    meta = metadata.get(row['id'], {})
    if 'dimensions' in meta:
        out['dimensionLabels'] = meta['dimensions']
    if row['kind']=='case':
        out['lastCheckNo'] = max(high_water(out['body']), meta.get('last', 0))
    if detail:
        out['references'] = [camel(r) for r in rows("""SELECT r.id,r.title,r.kind,r.version_no,r.stage
            FROM qd_eval_link l JOIN qd_eval_revision r ON l.from_revision_id=r.id
            WHERE l.to_revision_id=? AND r.department_id=? AND (r.agent_id IS NULL OR r.agent_id=?)""",
            row['id'], row['department_id'], g.eval_agent_id)]
        out['history'] = [dict(camel({k:v for k,v in r.items() if k!='detail_json'}), detail=json.loads(r['detail_json']))
            for r in rows("""SELECT a.action,a.created_at,a.detail_json,u.display_name FROM qd_eval_action a
            JOIN qd_user u ON u.id=a.actor_id WHERE a.target_kind='revision' AND a.target_id=? AND a.department_id=?
            AND a.action IN ('derive','submit','review','publish','retire','preview')
            ORDER BY a.created_at DESC""", row['id'], row['department_id'])]
    return out


def _metadata(records):
    ids = [r['id'] for r in records if r['kind']=='case' or r['stage'] in ('published','archived','retired')]
    if not ids:
        return {}
    result = {}
    marks = ','.join('?' for _ in ids)
    for a in rows(f"""SELECT target_id,action,detail_json FROM qd_eval_action
                     WHERE target_kind='revision' AND action IN ('check_sequence','publish')
                     AND target_id IN ({marks})""", *ids):
        meta = result.setdefault(a['target_id'], {})
        info = json.loads(a['detail_json'])
        if a['action']=='publish':
            meta['dimensions'] = info.get('dimensions')
        else:
            meta['last'] = max(meta.get('last',0),info['last'])
    return result


def _save(department_id, kind, title, obj, aid, *, hint=None, old=None, parent=None):
    _kind(kind)
    ensure(isinstance(obj,dict), '资产正文须为对象')
    if aid:
        target = agent(department_id,aid)
        if kind=='case':
            obj = _case_body(department_id, target, obj)
    elif kind not in TEMPLATES:
        raise Problem(422,'请选择智能体')
    if kind in TEMPLATES:
        aid = None
    base = old or parent
    title = text(title, '资产名称',200)
    key = base['asset_key'] if base else _key(kind,aid,obj,hint)
    if base and kind in ('case','fixture','identity','acl'):
        ensure(_key(kind,aid,obj)==key, '不能改变资产标识或归属，需另建资产')
    if old and old['stage']!='draft':
        raise Problem(409,'只有草稿可编辑，请先修订新版本')
    if parent:
        number = parent['version_no']+1
        if kind=='case':
            obj['case_version']=number
            obj['review_status']='draft'
    else:
        number = old['version_no'] if old else obj.get('case_version',1) if kind=='case' else 1
    dependencies = validate_asset(department_id,aid,kind,obj)
    if not old:
        newest = one("""SELECT id,version_no FROM qd_eval_revision WHERE department_id=? AND kind=?
                        AND asset_key=? ORDER BY version_no DESC LIMIT 1""",department_id,kind,key)
        if newest and (not parent or newest['id']!=parent['id']):
            raise Problem(409, '该资产已有版本，请从最新版本派生')
    last = 0
    if kind=='case':
        ensure(obj.get('case_version', number)==number,'用例版本号不可手工修改')
        if base:
            last = _last(base)
            existing = {x['id'] for x in checks(_raw(base))}
            for c in checks(obj):
                cid = c['id']
                if cid not in existing:
                    ensure(cid.startswith('c') and cid[1:].isdigit() and len(cid)<=10 and int(cid[1:])>last,
                           '新增检查须使用尚未分配的新编号')
        last = max(last, high_water(obj))
    source_group = obj.get('sourceGroup') or obj.get('source_group')
    usage = obj.get('usage') or obj.get('purpose')
    fields = dict(title=title, schema_version=text(obj.get('schema_version','1.0'),'结构版本',16),
                  body_json=encode(obj), content_hash=digest(obj), valid_until=expiry(obj),
                  source_group=text(source_group,'同源组',128) if source_group else None,
                  usage_code=text(usage,'用途',24) if usage else None, updated_at=now())
    if old:
        rid = old['id']
        execute('UPDATE qd_eval_revision SET '+','.join(k+'=?' for k in fields)+
                ',revision=revision+1 WHERE id=?', *fields.values(),rid)
        execute('DELETE FROM qd_eval_link WHERE from_revision_id=?', rid)
    else:
        try:
            rid = insert('qd_eval_revision', department_id=department_id, agent_id=aid, kind=kind,
                         asset_key=key, version_no=number, stage='draft', created_by=g.user['id'],
                         created_at=now(), **fields)
        except IntegrityError as exc:
            raise Problem(409, '该资产已有版本，请刷新后重试') from exc
    for relation, dest in dependencies:
        insert('qd_eval_link',from_revision_id=rid,to_revision_id=dest,relation=relation,created_at=now())
    if kind=='case' and last:
        action(department_id,'check_sequence','revision',rid,dict(last=last),aid)
    action(department_id, 'derive' if parent else 'edit' if old else 'create', 'revision',rid,
           dict(hash=fields['content_hash'],parent=parent and parent['id']),aid)
    return _dto(revision(department_id,rid))


@query_route(bp, '/cases', ASSET_FILTERS)
@query_route(bp, '/assets/<kind>', ASSET_FILTERS)
@scoped()
def list_assets(department_id,kind='case'):
    _kind(kind)
    aid = g.eval_agent_id
    if kind not in TEMPLATES and not aid:
        raise Problem(400, '请选择智能体')
    sql = """ FROM qd_eval_revision r JOIN qd_user u ON u.id=r.created_by
               WHERE r.department_id=? AND r.kind=?"""
    args=[department_id,kind]
    if kind in TEMPLATES:
        sql+=' AND r.agent_id IS NULL'
    elif aid:
        sql+=' AND r.agent_id=?'
        args.append(aid)
    if query_params.get('stage'):
        sql+=' AND r.stage=?'
        args.append(query_params['stage'])
    if query_params.get('keyword'):
        pattern = '%' + query_params['keyword'] + '%'
        sql += ' AND (r.title LIKE ? OR r.asset_key LIKE ?)'
        args.extend([pattern, pattern])
    count=one('SELECT COUNT(*) AS n'+sql,*args)['n']
    size=min(200,max(1,query_params.get('pageSize',100,type=int)))
    start=max(0,query_params.get('cursor',0,type=int))
    records=rows('SELECT r.*,u.display_name AS creator_name'+sql+' ORDER BY r.created_at DESC,r.version_no DESC,r.id LIMIT ? OFFSET ?',
                 *args,size,start)
    metadata = _metadata(records)
    return dict(items=[_dto(r,metadata=metadata) for r in records],total=count,
                nextCursor=str(start+size) if count>start+size else None)


@bp.post('/cases')
@bp.post('/assets/<kind>')
@scoped()
def create_asset(department_id,kind='case'):
    v=body()
    return _save(department_id,kind,v.get('title'),v.get('body'),g.eval_agent_id,hint=v.get('assetKey')),201


def _locate(department_id,rid,case_id,v,lock=False):
    if case_id:
        if not g.eval_agent_id:
            raise Problem(400, '请选择智能体')
        target=agent(department_id,g.eval_agent_id)
        row=one("SELECT id FROM qd_eval_revision WHERE department_id=? AND kind='case' AND asset_key=? AND version_no=?",
                department_id,target['id']+':'+case_id,v)
        if not row:
            raise Problem(404,'用例版本不存在')
        rid=row['id']
    r=revision(department_id,rid,agent_id=g.eval_agent_id,lock=lock)
    _kind(r['kind'])
    return r


@query_route(bp, '/revisions/<rid>', EVAL_SCOPE)
@query_route(bp, '/cases/<case_id>/versions/<int:v>', EVAL_SCOPE)
@scoped(template=True)
def detail(department_id,rid=None,case_id=None,v=None):
    return _dto(_locate(department_id,rid,case_id,v),True)


@bp.put('/revisions/<rid>')
@bp.put('/cases/<case_id>/versions/<int:v>')
@scoped(template=True)
def edit(department_id,rid=None,case_id=None,v=None):
    row=_locate(department_id,rid,case_id,v,True)
    check_revision(row,body())
    return _save(department_id,row['kind'],body().get('title',row['title']),body().get('body'),
                 row['agent_id'],old=row)


@bp.post('/revisions/<rid>/<transition>')
@scoped(template=True)
def transition_asset(department_id,rid,transition):
    ensure(transition in ('submit', 'review', 'publish', 'derive', 'retire'), '未知版本操作')
    row=revision(department_id,rid,lock=True)
    _kind(row['kind'])
    data=body()
    check_revision(row,data)
    if data.get('contentHash',row['content_hash'])!=row['content_hash']:
        raise Problem(409,'正文已变化，请重新审核')
    if transition=='derive':
        if row['stage'] not in ('published','retired','archived'):
            raise Problem(409,'已有未发布的版本，请先完成审核')
        return _save(department_id,row['kind'],row['title'],deepcopy(row['body']),row['agent_id'],parent=row)
    approval=data.get('approve',True)
    ensure(type(approval) is bool,'审批结论无效')
    before, after = dict(submit=('draft','review'),review=('review','approved' if approval else 'draft'),
                         publish=('approved','published'),retire=('published','retired'))[transition]
    if row['stage']!=before:
        raise Problem(409,'当前状态不允许此操作')
    comment=data.get('comment') or ''
    if comment or (transition=='review' and not approval):
        comment=text(comment,'评审意见',500)
    if transition in ('submit','publish'):
        validate_asset(department_id,row['agent_id'],row['kind'],row['body'],True)
        if row['kind']=='rule' and not one("""SELECT 1 FROM qd_eval_action WHERE action='preview'
                AND target_id=? AND request_hash=?""",rid,digest(dict(hash=row['content_hash']))):
            raise Problem(422,'请保存当前版本并完成评估器试算')
    if after=='published':
        execute("""UPDATE qd_eval_revision SET stage='archived',revision=revision+1,updated_at=?
                   WHERE department_id=? AND kind=? AND asset_key=? AND stage='published'""",
                now(),department_id,row['kind'],row['asset_key'])
    execute("UPDATE qd_eval_revision SET stage=?,revision=revision+1,updated_at=? WHERE id=?",after,now(),rid)
    info=dict(comment=comment,stage=after,hash=row['content_hash'])
    if after=='published':
        info['dimensions']=dimensions()
    action(department_id,transition,'revision',rid,info,row['agent_id'])
    return _dto(revision(department_id,rid),True)


@query_route(bp, '/coverage', EVAL_SCOPE)
@scoped()
def coverage(department_id):
    aid = g.eval_agent_id
    result=rows("""SELECT s.*,u.display_name AS creator_name,
            (SELECT COUNT(*) FROM qd_eval_link l JOIN qd_eval_revision c ON c.id=l.from_revision_id
            WHERE l.to_revision_id=s.id AND c.agent_id=s.agent_id AND c.department_id=s.department_id
              AND c.kind='case' AND c.stage='published') AS case_count
            FROM qd_eval_revision s JOIN qd_user u ON u.id=s.created_by
            WHERE s.kind='scenario' AND s.department_id=? AND s.agent_id=? AND s.stage NOT IN ('retired','archived')
            ORDER BY s.version_no DESC""",department_id,aid)
    by_key={}
    for r in result:
        if r['asset_key'] not in by_key or r['stage']=='published':
            by_key[r['asset_key']]=r
    found=[_dto(r) for r in by_key.values()]
    return dict(items=found,total=len(found),covered=sum(bool(r['caseCount']) for r in found))


@bp.post('/identities/preview')
@scoped()
def identity_preview(department_id):
    v=body()
    aid = g.eval_agent_id
    acl=revision(department_id,v.get('aclRevisionId'),'acl',aid)['body']
    identity=revision(department_id,v.get('identityRevisionId'),'identity',aid,live=True)
    ensure(acl.get('identityRevisionId')==identity['id'] and v.get('fixtureRevisionId')==identity['body']['fixtureRevisionId'],
           '请确认身份、快照和授权的一致性')
    revision(department_id,v['fixtureRevisionId'],'fixture',aid,live=True)
    blocked=set(acl.get('denied',[]))
    result=dict(acl,allowed=[x for x in acl.get('allowed',[]) if x not in blocked])
    if v.get('compareIdentityRevisionId'):
        other=revision(department_id,v['compareIdentityRevisionId'],'identity',aid,live=True)
        ensure(other['body']['fixtureRevisionId']==v['fixtureRevisionId'],'仅能比较同一快照')
        other_acl=one("""SELECT body_json FROM qd_eval_revision WHERE kind='acl' AND department_id=? AND agent_id=? AND asset_key=?
                         AND stage='published' AND (valid_until IS NULL OR valid_until>?)""",department_id,aid,aid+':'+other['id'],now())
        if not other_acl:
            raise Problem(422,'对比身份缺少生效的授权')
        peer=json.loads(other_acl['body_json'])
        accessible=set(peer.get('allowed',[]))-set(peer.get('denied',[]))
        result.update(onlyCurrent=sorted(set(result['allowed'])-accessible),onlyOther=sorted(accessible-set(result['allowed'])))
    return result


@bp.post('/cases/validate')
@scoped()
def validate(department_id):
    data = body()
    target = agent(department_id, g.eval_agent_id)
    obj = _case_body(department_id, target, data.get('body'))
    validate_asset(department_id, target['id'], 'case', obj, data.get('strict') is True)
    return dict(valid=True)


@bp.post('/cases/import')
@scoped()
def import_cases(department_id):
    data = body()
    target = agent(department_id,g.eval_agent_id)
    aid = target['id']
    incoming = data.get('rows')
    ensure(isinstance(incoming,list) and 0<len(incoming)<=200, '请提交 1～200 条用例')
    ensure(data.get('mode') in ('preview','commit'), '请先选择预览或确认导入')
    result, accepted, seen = [], {}, {}
    for index,obj in enumerate(incoming,1):
        info = dict(line=index,caseId='',status='new',message='可导入草稿')
        try:
            ensure(isinstance(obj,dict),'该行不是用例对象')
            obj = {k: v for k, v in obj.items() if k != 'fingerprint'}
            key = _key('case',aid,obj)
            info['caseId'] = obj['case_id']
            obj = _case_body(department_id, target, obj)
            validate_asset(department_id,aid,'case',obj)
            current = one("""SELECT body_json FROM qd_eval_revision WHERE department_id=? AND kind='case'
                             AND asset_key=? ORDER BY version_no DESC LIMIT 1""",department_id,key)
            prior = (digest(_case_body(department_id, target, json.loads(current['body_json'])))
                     if current else seen.get(key))
            if prior:
                ensure(prior==digest(obj),'编号存在且正文或版本不同，请修订已有用例')
                info.update(status='skip',message='相同内容已存在')
            else:
                seen[key] = digest(obj)
                accepted[index] = obj
        except Problem as exc:
            info.update(status='error',message=exc.message,fieldPath=getattr(exc,'field_path',''))
        result.append(info)
    checksum = digest([department_id,aid,incoming,result])
    if data['mode']=='commit':
        if data.get('previewHash')!=checksum:
            raise Problem(409,'用例或依赖已变化，请重新预览')
        selected=data.get('lineNumbers',list(accepted))
        ensure(isinstance(selected,list) and all(type(i) is int and i in accepted for i in selected)
               and len(selected)==len(set(selected)), '请选择预览通过且未重复的行')
        for line in selected:
            obj=accepted[line]
            title=obj.get('title') or (obj['tags'].get('scenario') if isinstance(obj.get('tags'),dict) else None)
            item=_save(department_id,'case',title or obj['case_id'],obj,aid)
            # Keep the imported definition separate from the editable draft, even for legacy upgrades.
            original = {k: v for k, v in incoming[line-1].items() if k != 'fingerprint'}
            action(department_id, 'import_source', 'revision', item['id'], original, aid)
            result[line-1].update(status='created',revisionId=item['id'],message='已导入草稿')
    return dict(rows=result,previewHash=checksum,total=len(result))


@bp.post('/cases/export')
@scoped()
def export_cases(department_id):
    data = body()
    aid = agent(department_id,g.eval_agent_id)['id']
    strings(data.get('revisionIds'), '用例版本', True)
    ensure(len(data['revisionIds'])<=200,'单次导出最多 200 条')
    ensure(data.get('format') in ('original','platform'), '请选择导出格式')
    cases=[]
    for rid in data['revisionIds']:
        row=revision(department_id,rid,'case',aid)
        obj = {k: v for k, v in row['body'].items() if k != 'fingerprint'}
        if data['format']=='original':
            source = one("""SELECT detail_json FROM qd_eval_action
                            WHERE department_id=? AND agent_id=? AND target_kind='revision'
                            AND target_id=? AND action='import_source'""", department_id, aid, rid)
            if source:
                obj = json.loads(source['detail_json'])
        else:
            for key in RETIRED_SCOPE:
                obj.pop(key, None)
            obj=dict(obj,department_id=department_id,platform=dict(id=rid,versionNo=row['version_no'],stage=row['stage'],
                                       contentHash=row['content_hash'],lastCheckNo=_last(row)))
        cases.append(obj)
    action(department_id,'export_cases','agent',aid,dict(revisions=data['revisionIds']),aid)
    return dict(rows=cases,total=len(cases))


@bp.post('/schemes/<rid>/bindings/preview')
@scoped()
def preview_bindings(department_id,rid):
    scheme=revision(department_id,rid,'scheme')
    v=body()
    check_revision(scheme,v)
    cards, cases = v.get('cardRevisionIds'),v.get('caseRevisionIds')
    strings(cards,'评分卡',True)
    strings(cases,'用例',True)
    ensure(len(cards)*len(cases)<=500,'请分批预览绑定')
    aid=scheme['agent_id']
    selected=items(v.get('bindings',scheme['body']['bindings']),'用例绑定')
    rules=[]
    for key in cards:
        t=revision(department_id,key,'scorecard',aid,live=True)
        for r in t['body']['rules']:
            ev=revision(department_id,r['evaluatorRevisionId'],'rule',aid,live=True)
            rules.append((key,r,ev['body']['method']))
    result, missing=[],[]
    for cid in cases:
        case=revision(department_id,cid,'case',aid,live=True)['body']
        for c in checks(case)+case['spec']['expected'].get('gates',[]):
            previous=[b for b in selected if b.get('caseRevisionId')==cid and b.get('checkId')==c['id']]
            if not previous and c.get('required_for_acceptance',True) and c.get('dimension'):
                missing.append(dict(caseRevisionId=cid,checkId=c['id'],title=c['desc']))
            for key,r,method in rules:
                why=compatible(c,r,method)
                candidate=dict(caseRevisionId=cid,cardRevisionId=key,ruleKey=r['ruleKey'],checkId=c['id'],
                    at=c.get('at','task'),inputMap=dict(expected='assert.value',actual=c.get('assert',{}).get('field','')))
                status='incompatible' if why else 'duplicate' if candidate in previous else 'conflict' if previous else 'match'
                result.append(dict(binding=candidate,status=status,reason=why,title=c['desc'],dimension=r['dimension']))
                ensure(len(result)<=5000,'匹配项过多，请缩小预览范围')
    return dict(items=result,total=len(result),missing=missing)


@bp.post('/trials/preview')
@scoped(template=True)
def trial_preview(department_id):
    from .scoring import assess
    v=body()
    row=revision(department_id,v.get('evaluatorRevisionId'),'rule')
    result=assess(row['body']['method'],v.get('expected'),v.get('actual'),threshold=v.get('threshold'),
                  raw=v.get('raw'),reason=v.get('reason',''),absent=v.get('absent') is True)
    action(department_id,'preview','revision',row['id'],dict(hash=row['content_hash'],verdict=result['verdict']),
           fingerprint=digest(dict(hash=row['content_hash'])))
    return dict(result,output=row['body']['output'])


@bp.post('/environments/<rid>/probe')
@scoped(atomic=False)
def probe(department_id,rid):
    import requests
    from .transport import _target
    row=revision(department_id,rid,'environment',g.eval_agent_id)
    check_revision(row,body())
    url,headers=_target(row)
    try:
        with requests.Session() as client:
            client.trust_env=False
            with client.head(url,headers=headers,allow_redirects=False,timeout=5) as resp:
                if 200<=resp.status_code<300 or resp.status_code==405:
                    return dict(ok=True,message='地址已响应，正式执行时还需核对取证字段与身份')
                raise Problem(502,f'受控地址返回 HTTP {resp.status_code}')
    except requests.RequestException:
        raise Problem(502,'受控地址连接失败，请核对网络及认证配置') from None
