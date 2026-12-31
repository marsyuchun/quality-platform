"""Shared validation for draft editing, imports, promotion and binding previews."""
from datetime import datetime
import re

from ..automation_validation import base_url
from ..db import Problem, now, rows
from .common import TEMPLATES, digest, encode, revision, text

METHODS = ('eq', 'exact_set', 'metric', 'acl', 'rubric')
DIMS = ('D1', 'D2', 'D3', 'D4', 'D5')
ID = re.compile(r'[a-zA-Z][a-zA-Z0-9_-]{0,79}')
PATH = re.compile(r'[a-zA-Z_][a-zA-Z0-9_-]*(?:\.[a-zA-Z_][a-zA-Z0-9_-]*){0,7}')
TYPES = ('string','integer','number','boolean','array','object','text','any')
KINDS = ('case', 'requirement', 'scenario', 'identity', 'fixture', 'acl', 'suite', 'environment', 'scheme', *TEMPLATES)


def ensure(value, reason, path=''):
    if not value:
        err = Problem(422, reason, 'VALIDATION_FAILED')
        err.field_path = path
        raise err


def structure(obj):
    ensure(isinstance(obj, dict), '版本正文须为 JSON 对象')
    ensure(len(encode(obj).encode()) <= 512 * 1024, '单条版本正文最大 512 KB')
    def inspect(v, depth):
        ensure(depth < 24, '对象层级过深')
        if isinstance(v, dict):
            for key, item in v.items():
                ensure(key.lower().replace('_', '') not in (
                    'token','authorization','accesstoken','password','apikey','secret','cookie','privatekey'),
                    '请仅使用受控凭据引用，不能保存密钥或口令')
                inspect(item, depth+1)
        elif isinstance(v, list):
            for item in v:
                inspect(item, depth+1)
    inspect(obj, 0)


def expiry(data):
    if not data.get('validUntil'):
        return None
    try:
        return datetime.strptime(data['validUntil'], '%Y-%m-%dT%H:%M:%S')
    except (ValueError, TypeError):
        raise Problem(422, '有效期须使用北京时间，精确到秒') from None


def dimensions():
    return {r['code']: r['label'] for r in rows("SELECT code,label FROM qd_dict_item WHERE type='评测维度' AND enabled=1")}


def strings(items, field, required=False):
    ensure(isinstance(items, list) and (items or not required) and
           all(isinstance(x, str) and x.strip() for x in items) and len(set(items)) == len(items),
           f'{field}须为无重复的文本列表', field)


def items(value, field, required=False):
    ensure(isinstance(value, list) and (value or not required) and all(isinstance(v, dict) for v in value),
           f'请检查 {field} 列表', field)
    return value


def checks(data):
    expected = data.get('spec', {}).get('expected', {})
    return expected.get('checks', [])+expected.get('process_checks', [])


def high_water(data):
    return max((int(x['id'][1:]) for x in checks(data) if re.fullmatch(r'c[0-9]{1,9}', x['id'])), default=0)


def validate_case(data, strict=False):
    ensure(isinstance(data.get('case_id'), str) and ID.fullmatch(data['case_id']), '请填写有效的用例编号', 'case_id')
    version = data.get('schema_version')
    legacy = version in (None,'1.0','1.1')
    ensure(legacy or version in ('2.0','2.1'), '暂不支持该结构版本', 'schema_version')
    ensure(not strict or not legacy, '旧版用例请完成字段映射并修订为 2.1 后再评审')
    ensure(type(data.get('case_version',1)) is int and 1 <= data.get('case_version',1) < 10**8, '用例版本必须是正整数')
    tags, spec = data.get('tags'), data.get('spec')
    ensure(isinstance(tags,dict) or (legacy and isinstance(tags,list)), '无效的用例标签', 'tags')
    ensure(isinstance(spec,dict) and isinstance(spec.get('expected'),dict), '请填写用例定义和预期', 'spec.expected')
    expected = spec['expected']
    multi = data.get('scenario_type') == 'multi_turn'
    ensure(multi or data.get('scenario_type','single_turn') == 'single_turn', '场景类型无效')
    steps = items(spec.get('steps', []), '步骤', multi)
    ensure((multi and len(steps) >= 2 and not spec.get('task')) or
           (not steps and not multi and isinstance(spec.get('task'), str) and spec['task'].strip()),
           '单轮填写问句，多轮至少两步，两者不能混用', 'spec.steps')
    config = spec.get('config', {})
    ensure(isinstance(config, dict), '执行约束必须为对象', 'spec.config')
    turns = config.get('max_turns', len(steps) or 1)
    latency = config.get('max_latency_seconds', 30)
    ensure(type(turns) is int and turns == (len(steps) or 1), '最大轮次与步骤数不符', 'spec.config.max_turns')
    ensure(type(latency) in (int, float) and 0 < latency < float('inf'),
           '最大耗时须为正数', 'spec.config.max_latency_seconds')
    ensure(type(config.get('retrieval_context_required', False)) is bool,
           '检索上下文要求须为布尔值', 'spec.config.retrieval_context_required')
    enabled = {'answer', 'wait_selection'}
    if version == '2.1':
        enabled.update(('clarify', 'refuse', 'recoverable_error'))
    positions = {}
    for i, s in enumerate(steps):
        path = f'spec.steps.{i}'
        sid = text(s.get('id'), '步骤编号',80)
        ensure(sid == s['id'] and sid not in ('task', 'end') and sid not in positions,
               '请勿重复使用步骤编号或使用保留编号', path+'.id')
        action = s.get('action')
        ensure(action in ('ask', 'select', 'click_followup', 'ask_from_card') and (i or action == 'ask'),
               '操作无效，首步必须为提问', path+'.action')
        text(s.get('text'), '步骤内容', 30000)
        strings(s.get('allowed_next', []), '后续动作', True)
        ensure(set(s['allowed_next']) <= enabled, '此版本不支持该响应', path+'.allowed_next')
        if version == '2.1' and action != 'ask':
            ensure(s.get('source_step'), '点选或卡片追问须指定来源步骤', path+'.source_step')
            ensure(isinstance(s.get('selector'), dict) and s['selector'] and
                   all(v is not None and v != '' for v in s['selector'].values()),
                   '请设置非空的匹配条件', path+'.selector')
        delta = s.get('context_delta', {})
        ensure(isinstance(delta, dict) and set(delta) <= {'keep', 'set', 'clear'} and
               isinstance(delta.get('set', {}), dict), '请核对上下文更正配置', path+'.context_delta')
        for group in ('keep', 'clear'):
            strings(delta.get(group, []), path+'.context_delta.'+group)
        fields = [*delta.get('keep', []), *delta.get('set', {}), *delta.get('clear', [])]
        ensure(len(fields) == len(set(fields)), '同一条件不能同时保留、更正或清除', path+'.context_delta')
        positions[sid] = i

    # The graph is forward-only. Intersect the sets of guaranteed predecessors
    # at each join so a selection cannot use an earlier step skipped by a branch.
    predecessors = {0: 0}
    for i, s in enumerate(steps):
        path = f'spec.steps.{i}'
        ensure(i in predecessors, '此步骤没有可达的入口', path)
        before = predecessors.pop(i)
        if 'source_step' in s:
            source = s['source_step']
            ensure(isinstance(source, str) and source in positions and before & (1 << positions[source]),
                   '来源必须是所有到达当前步骤的路径都已执行的前置步骤', path+'.source_step')
        allowed = s['allowed_next']
        branch = s.get('next_by_action')
        if branch is None and len(allowed) == 1:
            branch = {allowed[0]: steps[i+1]['id'] if i+1 < len(steps) else 'end'}
        ensure(isinstance(branch, dict) and set(branch) == set(allowed),
               '请为每种允许的响应指定后续步骤或 end', path+'.next_by_action')
        for dest in branch.values():
            if dest == 'end':
                continue
            ensure(isinstance(dest, str) and positions.get(dest, -1) > i,
                   '跳转目标须为后续步骤或 end', path+'.next_by_action')
            index = positions[dest]
            visited = before | (1 << i)
            predecessors[index] = predecessors.get(index, visited) & visited
    check_ids = set()
    for group, dims in [('checks', ('D1',)), ('process_checks', DIMS[1:]), ('gates', ('D6',))]:
        for i, x in enumerate(items(expected.get(group, []), group, group=='checks')):
            path = f'spec.expected.{group}.{i}'
            key = text(x.get('id'), '检查编号', 80)
            ensure(key not in check_ids and key==x['id'], '检查项或门禁编号重复或有多余空格', path+'.id')
            check_ids.add(key)
            text(x.get('desc'), '检查内容', 8000)
            gate = group=='gates'
            ensure(x.get('dimension', 'D6' if gate else 'D1' if legacy else '') in dims,
                   '主维度与所属检查分组不匹配', path+'.dimension')
            at = x.get('at', 'task')
            ensure(isinstance(at, str) and (at == 'task' or at in positions), '检查项对应的步骤不存在', path+'.at')
            if 'applies_when' in x:
                when = x['applies_when']
                ensure(version == '2.1' and not gate and isinstance(when, dict) and set(when) == {'step', 'action'} and
                       isinstance(when['step'], str) and when['step'] in positions and
                       when['action'] in steps[positions[when['step']]]['allowed_next'],
                       '适用条件须引用当前用例的步骤及该步允许的响应', path+'.applies_when')
            if legacy:
                continue
            strings(x.get('evidence', []), '必要证据', True)
            if gate:
                continue
            ensure(x.get('type', 'content') in ('content', 'format', 'action'), '请选择有效的检查类型', path+'.type')
            ensure(type(x.get('required_for_acceptance', True)) is bool, '请明确检查项是否必需', path+'.required_for_acceptance')
            ensure(x.get('nature') in ('objective','subjective'), '请选择主观或客观判定', path)
            if x.get('nature')=='subjective':
                anchors = x.get('anchors')
                ensure(isinstance(anchors,dict) and all(anchors.get(i) for i in ('0','3','5')) and not x.get('assert'),
                       '主观项需填写 0、3、5 分锚点，不允许同时使用断言', path)
            a = x.get('assert')
            if a is not None or x.get('type')=='action':
                ensure(isinstance(a,dict) and a.get('op') in ('eq','exact_set') and a.get('value') is not None
                       and isinstance(a.get('field'),str) and PATH.fullmatch(a['field']), '请核对断言方法、字段和预期', path)
                if a['op']=='exact_set':
                    strings(a['value'], '预期编号集合')
    if not legacy:
        scoring = checks(data)
        derived = sorted({'D6', 'D7', *(check['dimension'] for check in scoring)})
        ensure(spec.get('dimensions', derived) == derived, '维度清单与实际检查项不符', 'spec.dimensions')
        for field, entries in [('nature', scoring), ('delivery_nature', expected['checks'])]:
            natures = {x['nature'] for x in entries}
            derived_nature = next(iter(natures)) if len(natures) == 1 else 'mixed'
            ensure(tags.get(field, derived_nature) == derived_nature, '判定性质与检查项不符', 'tags.'+field)
    if strict:
        text(tags.get('rubric_version'), '评分口径版本')
        ensure(any(x.get('required_for_acceptance',True) for x in expected['checks']), '请至少设置一项必需的交付检查')
        gates = {x['id'] for x in expected.get('gates',[])}
        ensure({'acl','readonly'} <= gates, '请配置授权与只读两项基础门禁')
        strings(expected.get('must_not', []), 'spec.expected.must_not')
        for i, ban in enumerate(expected.get('must_not',[]),1):
            ensure(any(g['id']==f'ban{i}' and g['desc']==ban for g in expected['gates']), '专属禁令须有对应的独立门禁')


def validate_rule(data):
    ensure(data.get('method') in METHODS, '不支持的判定方法')
    ensure(ID.fullmatch(text(data.get('output'), '输出名称', 64)), '无效输出名称')
    ensure(not {'script','code','python','javascript'} & data.keys(), '不允许执行自定义脚本')
    if data['method']=='rubric':
        a = data.get('anchors')
        ensure(isinstance(a,dict) and all(a.get(i) for i in ('0','3','5')), '请定义 0、3、5 分量表锚点')


def validate_card(data, resolve):
    ensure(not set(data)-{'rules','description','owner','scope','scenarioType'}, '模板只能保存复用规则及适用范围')
    keys = set()
    for r in items(data.get('rules'), '模板规则', True):
        ensure(not set(r)-{'ruleKey','title','dimension','evaluatorRevisionId','output','required','threshold',
                            'evidence','inputType','inputs','type','when','purpose'}, '请在评测方案中配置具体用例、步骤和字段映射')
        key = text(r.get('ruleKey'), '规则键',80)
        ensure(ID.fullmatch(key) and key not in keys, '规则标识无效或重复')
        keys.add(key)
        text(r.get('title'), '规则名称')
        strings(r.get('evidence'), '规则证据', True)
        ev = resolve('rule', r.get('evaluatorRevisionId'))
        method = ev['method']
        ensure(ev['output']==r.get('output') and type(r.get('required')) is bool, '请核对输出和是否必需')
        ensure(r.get('inputType') in TYPES, '请明确输入类型')
        ensure(r.get('dimension') in (('D6',) if method=='acl' else DIMS), '主维度与评估器不兼容')
        threshold = r.get('threshold')
        ensure((method=='acl' and threshold is None and r['required']) or
               (method=='rubric' and type(threshold) is int and 0 <= threshold <= 5) or
               (method not in ('rubric','acl') and threshold==100), '合格线不适用于当前评估器')
        if 'inputs' in r:
            ensure(r['inputs']==['expected','actual'], '模板只声明命名输入，具体取值请在方案中配置')


def compatible(check, rule, method):
    if check.get('dimension','D6')!=rule['dimension']:
        return '主维度不同'
    if not set(check.get('evidence',[])) <= set(rule['evidence']):
        return '必要证据未覆盖'
    if check.get('required_for_acceptance',True) != rule['required']:
        return '验收用途不同'
    a = check.get('assert', {})
    if check.get('nature')=='subjective':
        return '' if method=='rubric' else '主观检查需要量表'
    if method=='rubric' or (a and a.get('op')!=method and not (method=='metric' and a['op']=='eq')):
        return '判定方法与断言不匹配'
    val = a.get('value')
    types = {'string':str, 'integer':int, 'object':dict, 'array':list, 'number':(float,int),
             'boolean':bool, 'text':str}
    ty = types.get(rule['inputType'])
    if val is not None and ty and (not isinstance(val, ty) or (isinstance(val,bool) and ty!=bool)):
        return '预期值类型不同'
    return ''


def compile_bindings(data, resolve, strict):
    weights = data.get('weights')
    ensure(isinstance(weights,dict) and set(weights)==set(DIMS) and all(type(n) in (int,float) and n>=0
           for n in weights.values()) and sum(weights.values())==100, '五个质量维度的非负权重之和应为 100%')
    chosen, seen, fields, cases = [], {}, {}, {}
    for b in items(data.get('bindings',[]), '用例绑定', strict):
        target = b.get('caseRevisionId')
        card = resolve('scorecard',b.get('cardRevisionId'))
        case = resolve('case',target)
        cases[target] = case
        rule = next((r for r in card['rules'] if r['ruleKey']==b.get('ruleKey')),None)
        ensure(rule, '模板规则不存在')
        check = next((x for x in checks(case)+case['spec']['expected'].get('gates',[])
                      if x['id']==b.get('checkId')),None)
        ensure(check and check.get('at','task')==b.get('at'), '检查项或检查步骤不一致')
        ev = resolve('rule',rule['evaluatorRevisionId'])
        problem = compatible(check,rule,ev['method'])
        ensure(not problem, problem)
        if ev['method']=='rubric':
            text(b.get('reviewerId'), '人工评审责任人', 80)
        source = b.get('inputMap')
        ensure(isinstance(source,dict) and set(source)=={'expected','actual'} and
               all(isinstance(path,str) and PATH.fullmatch(path) for path in source.values()), '输入映射须为合法字段路径')
        ensure(source['expected']=='assert.value' or source['expected'].startswith('fixture.'), '预期须来自用例断言或快照')
        if strict and ev['method'] not in ('rubric','acl') and source['expected']=='assert.value':
            ensure(check.get('assert'), '该检查缺少断言，请补充预期或绑定独立真值')
        key = (target,b['at'],check['id'])
        sig = digest(b)
        if key in seen:
            ensure(sig==seen[key], '同一检查存在多个判定来源，需先确认替换')
            continue
        if check.get('assert'):
            assertion_key = (target,b['at'],check['assert']['field'])
            ensure(assertion_key not in fields, '同一步骤的同一对象字段已绑定，请合并重复检查后再提交')
            fields[assertion_key] = sig
        seen[key] = sig
        chosen.append(b)
    if strict:
        for cid, case in cases.items():
            ensure(all((cid,c.get('at','task'),c['id']) in seen for c in checks(case)
                       if c.get('required_for_acceptance',True)), '有必需检查未绑定，不能提交方案')
            ensure(any(weights[c['dimension']]>0 for c in checks(case)), '该用例可用维度的总权重为零')
    data['bindings'] = chosen
    return chosen


def validate_asset(department_id, aid, kind, data, strict=False):
    """Return the exact revision dependencies to be written with this version."""
    structure(data)
    links = {}
    def resolve(ref_kind, key):
        key = text(key, '依赖版本', 36)
        if key not in links:
            links[key] = revision(department_id, key, ref_kind, aid, live=True)
        ensure(links[key]['kind']==ref_kind, '依赖类型不匹配')
        return links[key]['body']

    def ref(ref_kind, optional=False):
        key = data.get(ref_kind+'RevisionId')
        if not key and (optional or not strict):
            return None
        return resolve(ref_kind, key)

    if strict:
        ensure(set(dimensions())==set(DIMS)|{'D6','D7','D8'}, '评测维度字典缺项，请联系管理员')
        ensure(not expiry(data) or expiry(data)>now(), '资产已过期，请更新有效期')
    if kind=='environment':
        mode = data.get('accessMode')
        ensure(mode in ('http','page','import'), '请选择接入方式')
        if mode=='http':
            if strict or data.get('url'):
                base_url(data.get('url'))
            if strict:
                ensure(data.get('responseMode') in ('sse','json'), '选择 HTTP 响应格式')
            timeout = data.get('timeoutMs',10000)
            ensure(type(timeout) is int and 1000<=timeout<=60000, '请求超时为 1000～60000 毫秒')
            for key in ['promptField','conversationField','answerField','credentialRef']:
                if data.get(key):
                    ensure(ID.fullmatch(text(data[key],key,80)), '无效的字段名称或凭据引用')
            mapping = data.get('fieldMap', {})
            ensure(isinstance(mapping,dict) and all(ID.fullmatch(k) and isinstance(v,str) and PATH.fullmatch(v)
                for k,v in mapping.items()), '响应映射必须由字段名和 JSON 字段路径组成')
        elif mode=='page' and strict:
            base_url(data.get('url'))
            text(data.get('runnerRef'), '采集环境')
    elif kind=='identity':
        fixture = ref('fixture')
        text(data.get('alias'), '账号别名')
        if strict:
            ensure(data.get('identityType') in ('sales','company_l2','company_l1','hq'), '请确认身份类型')
            text(data.get('accountRef'), '受控账号引用')
            text(data.get('organization'), '所属组织')
            ensure(data.get('enabled',True) is True, '身份未启用')
            ensure(not fixture.get('aliases') or data['alias'] in fixture['aliases'], '该快照未登记当前账号别名')
        ref('environment', True)
    elif kind=='acl':
        ref('identity')
        if strict:
            text(data.get('scope'),'权限范围',500)
            text(data.get('authority'),'授权依据',500)
            for name in ('allowed','denied','actions','fields'):
                strings(data.get(name,[]),name,name=='actions')
    elif kind=='fixture':
        text(data.get('fixtureId'), '快照标识')
        strings(data.get('aliases',[]),'账号别名')
        if strict:
            for name in ('source','reference','truthRef','businessTime','timezone'):
                text(data.get(name),name,500)
    elif kind=='scenario':
        ref('requirement',True)
    elif kind=='suite':
        values=data.get('caseRevisionIds',[])
        strings(values, '评测集用例',strict)
        for key in values:
            resolve('case',key)
    elif kind=='case':
        validate_case(data,strict)
        ref('scenario')
        fixture, identity, acl = ref('fixture'), ref('identity'), ref('acl')
        if strict:
            ensure(identity['fixtureRevisionId']==data['fixtureRevisionId'] and
                   acl['identityRevisionId']==data['identityRevisionId'], '快照、身份与授权版本不一致')
            tags = data['tags']
            ensure(tags.get('actor')==identity['alias'] and tags.get('fixture_id')==fixture['fixtureId'],
                   '用例引用的快照或账号别名不一致')
        for key in data.get('requirement_ids') or []:
            resolve('requirement', key)
    elif kind=='rule':
        validate_rule(data)
    elif kind=='scorecard':
        validate_card(data,resolve)
    elif kind=='scheme':
        compile_bindings(data,resolve,strict)
    elif kind!='requirement':
        raise Problem(422, '未知资产类型')
    if strict:
        visited=set()
        def verify_dependencies(row):
            if row['id'] in visited:
                return
            visited.add(row['id'])
            for link in rows('SELECT to_revision_id FROM qd_eval_link WHERE from_revision_id=?',row['id']):
                verify_dependencies(revision(department_id,link['to_revision_id'],agent_id=aid,live=True))
        for item in links.values():
            verify_dependencies(item)
    return [(item['kind'],key) for key,item in links.items()]
