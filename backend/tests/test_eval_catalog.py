"""Catalog, dictionary and session checks on temporary stores only."""
from copy import deepcopy
from uuid import uuid4

import pytest

from qa_diamond import create_app
from qa_diamond.auth import password_hash
from qa_diamond.db import execute, one, transaction
from qa_diamond.evaluation.transport import invoke


@pytest.fixture
def portal(tmp_path):
    password = 'TestEval473!'
    app = create_app(dict(TESTING=True, RUNTIME_DIR=str(tmp_path), ADMIN_PASSWORD=password))
    with app.app_context(), transaction():
        execute("UPDATE qd_user SET must_change_password=0 WHERE username='admin'")
        execute("""INSERT INTO qd_user(id,username,display_name,password_hash,role_code,must_change_password,
                   created_at,updated_at) VALUES('qa-test','qa-test','QA',?,'QA',0,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)""",
                password_hash(password))
        execute("INSERT INTO qd_user_department VALUES('qa-test','platform')")

    def login(name):
        client = app.test_client()

        def call(method, path, data=None, *, expected=200, key=None):
            headers = {}
            if method != 'GET':
                csrf = client.get('/api/auth/csrf').json
                headers = {csrf['headerName']:csrf['token'],'Idempotency-Key':key or str(uuid4())}
            result = client.open('/api/'+path, method=method, json=data, headers=headers)
            assert result.status_code == expected, (path,result.json)
            return result.json

        call('POST','auth/login',dict(username=name,password=password))
        return call

    return app, login('admin'), login('qa-test')


ROOT = 'agent-eval/agents'
SCOPE = '?departmentId=platform'
NEW = dict(agentKey='example-1', name='评测助手', versionNo='v1.0', accessMode='import')


def test_anon_csrf_department_and_version_boundaries(portal):
    app, admin, user = portal
    for path in ('/api/agent-eval/agents', '/api/agent-eval/projects/x/assets/case'):
        denied = app.test_client().get(path)
        assert denied.status_code==401 and denied.json['request_id']
    assert app.test_client().post('/api/agent-eval/agents',json={}).status_code==403
    assert not user('GET', ROOT+SCOPE)['items']
    a = user('POST', ROOT+SCOPE, NEW, expected=201, key='create')
    assert a['id']==user('POST', ROOT+SCOPE, NEW, expected=201, key='create')['id']
    user('POST', ROOT+SCOPE, dict(NEW, name='另一个'), expected=409, key='create')
    user('POST', ROOT+SCOPE, dict(NEW, projectId='wrong'), expected=400)
    user('GET', ROOT+'?departmentId=other', expected=404)
    assert admin('GET', ROOT+SCOPE)['items'][0]['id']==a['id']
    assert 'roles' not in admin('GET', ROOT+SCOPE)['items'][0]
    assert 'roles' not in a and 'projectId' not in a
    path = ROOT+'/'+a['id']+'/version'+SCOPE
    admin('GET', 'agent-eval/projects'+SCOPE, expected=410)
    admin('PUT', 'agent-eval/projects/old/members/qa-test'+SCOPE, dict(roles=['manage'], revision=0), expected=410)
    with app.app_context(), transaction():
        assert one("SELECT COUNT(*) n FROM qd_business_line")["n"] == 0
    v = user('PUT', path, dict(versionNo='v1.1', revision=1), key='change')
    assert 'roles' not in v
    assert user('PUT', path, dict(versionNo='v1.1',revision=1),key='change')==v
    user('PUT', path, dict(versionNo='v2',revision=1),expected=409)
    user('PUT', path, dict(versionNo='v1.1',revision=2))
    user('PUT', path, dict(versionNo='v1.0',revision=2))
    versions = user('GET', ROOT+'/'+a['id']+'/versions'+SCOPE)['items']
    assert [r['versionNo'] for r in versions]==['v1.0','v1.1','v1.0']
    assert versions[0]['current'] and versions[0]['id'] != versions[-1]['id']
    with app.app_context(),transaction():
        execute("DELETE FROM qd_user_department WHERE user_id='qa-test'")
    user('GET', ROOT+SCOPE,expected=404)
    user('PUT', path, dict(versionNo='v1.1', revision=1), key='change', expected=404)
    user('POST', ROOT+SCOPE, NEW, expected=404, key='create')


def test_dictionary_permissions(portal):
    _, admin, user = portal
    path='dictionary-items'
    assert user('GET',path+'?type=测试身份')['total']==4
    user('GET',path+'?type=测试身份&includeDisabled=true',expected=403)
    item=user('GET',path+'?type=评测维度')['items'][3]
    assert item['label']=='工具实调'
    route=path+'/'+item['id']
    data=dict(revision=1,label='工具实际调用')
    user('PUT',route,data,expected=403)
    admin('PUT',route,dict(data,enabled=False),expected=422)
    assert admin('PUT',route,data)['revision']==2
    admin('PUT',route,data,expected=409)
    fixed=user('GET',path+'?type=测试身份')['items'][0]
    admin('PUT',path+'/'+fixed['id'],data,expected=422)
    mode=admin('GET',path+'?type=执行方式')['items'][0]
    admin('PUT',path+'/'+mode['id'],dict(revision=1,enabled=False))
    assert user('GET',path+'?type=执行方式')['total']==2


def test_sse_preserves_events_without_sending_hidden_expectations(monkeypatch,portal):
    app, _, _ = portal
    url='https://example.invalid/chat'
    env={'agent_id':'agent','body':dict(url=url,accessMode='http',responseMode='sse',promptField='query')}
    app.config['EVAL_TARGETS']={'agent':{'default':{'url':url,'accounts':{'acct':'dummy'}}}}
    calls=[]
    class Reply:
        status_code=200

        def __enter__(self):
            return self

        def __exit__(self,*_):
            pass

        def iter_content(self,size):
            for part in ('data: {"id":"1","type":"CUSTOM","value":{"run_id":"workflow"}}\n\n',
                         'data: {"id":"1","type":"RUN_FINISHED","conversation_id":"c","request_id":"r",'
                         '"outcome":{"type":"interrupt","interrupts":[{"message":"{\\"options\\":[{\\"id\\":\\"B\\"}]}"}]}}\n\n'):
                yield part.encode()

    def post(_, target, **options):
        assert target==url and not options['allow_redirects']
        calls.append(deepcopy(options['json']))
        return Reply()
    monkeypatch.setattr('requests.Session.post',post)
    with app.app_context():
        from qa_diamond.db import Problem
        with pytest.raises(Problem):
            invoke(dict(env,agent_id='other'),'test',account_ref='acct')
        observed=invoke(env,'提问',account_ref='acct')
    assert calls==[{'query':'提问'}]
    assert len(observed['events'])==2 and observed['events'][0]['workflowRunId']=='workflow'
    assert observed['interrupts'][0]['message']['options']==[{'id':'B'}]
    assert observed['conversationId']=='c' and observed['requestId']=='r'


def test_catalog_department_isolation_without_automation(portal):
    app, admin, user = portal
    for key in ('url', 'credentialRef', 'businessLineId', 'business_line_id', 'businessLineName', 'projectId'):
        user('POST', ROOT+SCOPE, {**NEW, key:'old'}, expected=400)
    user('GET', ROOT+'?departmentId=engineering', expected=404)
    user('GET', ROOT+SCOPE+'&businessLineId=child', expected=400)
    child = admin('POST', ROOT, dict(NEW, departmentId='engineering'), expected=201)
    user('GET', ROOT+'/'+child['id']+SCOPE, expected=404)
    admin('PUT', ROOT+'/'+child['id']+'/version'+SCOPE, dict(versionNo='v2', revision=1), expected=404)
    first = user('POST', ROOT+SCOPE, NEW, expected=201)
    assert first['departmentId']=='platform'
    assert not {'projectId','businessLineId','businessLineName'} & first.keys()
    assert user('POST', ROOT+SCOPE, NEW, expected=409)['code']=='AGENT_KEY_EXISTS'
    admin('POST', ROOT+SCOPE, dict(NEW, agentKey='second'), expected=201)
    assert user('GET', ROOT+SCOPE)['total'] == 2
    assert user('POST', ROOT+'/query', dict(departmentId='platform', keyword='second'))['total']==1
    base = 'agent-eval/assets/environment'
    user('GET', base+SCOPE+'&agentId='+child['id'], expected=404)
    user('GET', base+SCOPE+'&projectId=old', expected=400)
    user('GET', base+SCOPE+'&departmentId=engineering', expected=404)
    user('GET', base+SCOPE+'&businessLineId=line-2', expected=400)
    user('GET', base+SCOPE, expected=400)
    user('GET', 'agent-eval/business-lines/biz/assets/environment'+SCOPE, expected=410)
    user('POST', 'agent-eval/business-lines/biz/cases', {}, expected=410)
    with app.app_context(), transaction():
        assert not one('SELECT id FROM qd_business_line')
        for table in ('qd_eval_agent', 'qd_eval_revision', 'qd_eval_action'):
            assert one(f"SELECT COUNT(*) n FROM {table} WHERE department_id='platform'")['n'] > 0
            assert not one(f"SELECT id FROM {table} WHERE department_id NOT IN ('platform','engineering')")


def test_members_can_edit_each_others_environment_and_revocation_blocks_replay(portal):
    app, admin, user = portal
    a = user('POST', ROOT+SCOPE, NEW, expected=201)
    scope = SCOPE+'&agentId='+a['id']
    endpoint = 'agent-eval/assets/environment'+scope
    draft = user('GET', endpoint)['items'][0]
    assert draft['body']['accessMode'] == 'import'
    path = 'agent-eval/revisions/'+draft['id']
    values = dict(body=dict(accessMode='http', responseMode='json', url='https://private.invalid',
                            credentialRef='hidden'), revision=draft['revision'])

    admin('POST', path+'/bad-transition'+scope, dict(revision=1), expected=422)
    saved = admin('PUT', path+scope, values, key='edit')
    assert saved['body']['credentialRef'] == 'hidden'
    pending = user('POST', path+'/submit'+scope, dict(revision=saved['revision'], comment='internal'))
    for detail in [user('GET', endpoint)['items'][0], user('GET', path+scope), admin('GET', path+scope)]:
        assert detail['body']['url'] == 'https://private.invalid'
        assert detail['body']['credentialRef'] == 'hidden'
    review = dict(revision=pending['revision'])
    approved = user('POST', path+'/review'+scope, review, key='approve')
    admin('POST', path+'/publish'+scope, dict(revision=approved['revision']))
    assert user('POST', path+'/review'+scope, review, key='approve') == approved
    with app.app_context(), transaction():
        execute("DELETE FROM qd_user_department WHERE user_id='qa-test'")
    user('POST', path+'/review'+scope, review, key='approve', expected=404)
    user('GET', path+scope, expected=404)
