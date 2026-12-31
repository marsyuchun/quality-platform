import test from 'node:test'
import assert from 'node:assert/strict'
import { api, clearCsrf } from '../src/api/client.ts'
import { evaluationClient, dictionary } from '../src/evaluation/client.ts'
import { versionFormat, selectedAgent, registration, dictionaryChanges, dimensionLabel } from '../src/evaluation/model.ts'
import { roleValidation, userAccessChanges } from '../src/roles.ts'
import { assetForm, assetPayload } from '../src/evaluation/assetModel.ts'

test('只按有权部门登记，忽略旧归属和连接凭据，切换接入方式丢弃 HTTP 响应配置', () => {
  const value = { departmentId:'qa', agentKey:'agent-1', name:' 场景验证 ', accessMode:'import', responseMode:'sse', versionNo:'' }
  const register = patch => registration({ ...value, ...patch }, ['qa'])
  const fields = {departmentId:'qa', agentKey:'agent-1', name:'场景验证', accessMode:'import'}
  assert.deepEqual(register({}), fields)
  assert.deepEqual(register({projectId:'p',businessLineId:'old',apiKey:'unused'}), fields)
  for (const patch of [{ departmentId:'it' }, { departmentId:'' }, { agentKey:'untitled!' }, { versionNo:'汉字' }]) {
    assert.throws(() => register(patch))
  }
  const agents = [{ id:'other', departmentId:'it' }, { id:'first', departmentId:'qa' }, { id:'second', departmentId:'qa' }]
  assert.equal(selectedAgent(agents, 'qa', 'other').id, 'first')
  assert.equal(selectedAgent(agents, 'qa', 'second').id, 'second')
  assert.equal(selectedAgent(agents, 'gone', 'first'), undefined)
  assert(versionFormat.test('v1.2.3-rc.1+dev'))
  assert(!versionFormat.test('a'.repeat(65)))
})

test('维度改名与排序保持固定编码及启用状态，身份只读', () => {
  const entry = {id:'1', type:'评测维度', label:'工具实调', code:'D4', enabled:true, sortOrder:40, revision:2}
  assert.deepEqual(dictionaryChanges(entry,[entry]), { label:'工具实调', sortOrder:40, revision:2 })
  assert.throws(() => dictionaryChanges({ ...entry, label:'D4' }, []))
  assert.throws(() => dictionaryChanges({ ...entry, type:'测试身份' }, []))
  assert.throws(() => dictionaryChanges(entry, [{ ...entry, id:'duplicate' }]))
  assert.throws(() => dictionaryChanges({ ...entry, sortOrder:0.1 }, []))
  const mode = dictionaryChanges({ ...entry, type:'执行方式', enabled:false }, [])
  assert.equal(mode.enabled, false)
})

test('已发布资产的主维度使用发布快照，未发布版本使用当前字典，缺项不回显编码', () => {
  const entries = [{code:'D4',label:'工具调用核验'}]
  const old = {history:[{action:'publish',detail:{dimensions:{D4:'工具实调'}}}]}
  assert.equal(dimensionLabel('D4',entries,old),'工具实调')
  assert.equal(dimensionLabel('D4',entries,{dimensionLabels:{D4:'实调验证'}}),'实调验证')
  assert.equal(dimensionLabel('D4',entries,{}),'工具调用核验')
  assert.equal(dimensionLabel('D4',[]),'维度待核对')
})

test('只有管理员新建测试身份时预选总部权限，已有绑定保持不变', () => {
  assert.equal(assetForm('identity',true).identityType,'hq')
  assert.equal(assetForm('identity',false).identityType,'')
  assert.equal(assetForm('identity',true,{ identityType:'sales' }).identityType,'sales')
  assert.equal(assetForm('identity',true,{}).identityType,'')
  assert.throws(() => assetPayload('identity',assetForm('identity',true)), /生效快照/)
  const acl = assetPayload('acl', assetForm('acl',true,{identityRevisionId:'v1',actions:['查询']}))
  assert.deepEqual([acl.allowed,acl.denied,acl.actions,acl.fields],[[],[],['查询'],[]])
  assert.deepEqual(assetPayload('acl', {identityRevisionId:'version', allowed:'a，b,a\nc',validUntil:'2027-01-02T09:30'}), {
    identityRevisionId:'version', allowed:['a','b','c'],validUntil:'2027-01-02T09:30:00',
  })
})

test('受控环境只允许无凭据入口，字段映射唯一，切换导入清除连接字段', () => {
  const draft = assetForm('environment',false,{accessMode:'http',fieldMap:{total:'data.total'},url:'https://qa.invalid'})
  assert.deepEqual(assetPayload('environment',draft).fieldMap,{ total:'data.total' })
  for (const url of ['https://x.test?x=1','https://user@example.invalid','file:///tmp/test']) {
    assert.throws(() => assetPayload('environment',{...draft,url}))
  }
  assert.throws(() => assetPayload('environment',{...draft,fieldMap:[...draft.fieldMap,...draft.fieldMap]}))
  assert.deepEqual(assetPayload('environment',{...draft, accessMode:'import'}),{accessMode:'import'})
  const steps = ['选择客户，核对结果', '下一页', '下一页']
  const page = assetForm('environment',false,{accessMode:'page',captureSteps:steps})
  assert.deepEqual(assetPayload('environment',page),{accessMode:'page',captureSteps:steps})
  const scenario = assetForm('scenario',false,{risks:['敏感信息','越权访问']})
  assert.equal(scenario.risks,'敏感信息、越权访问')
  assert.deepEqual(assetPayload('scenario',scenario).risks,['敏感信息','越权访问'])
})

test('评测请求固定部门和智能体、翻页、写入携带幂等键与 CSRF，撤销页面后不再提交', async t => {
  const original = api.defaults.adapter
  clearCsrf()
  const calls = []
  api.defaults.adapter = async cfg => {
    if (cfg.url === '/auth/csrf') return { status:200,data:{headerName:'X-CSRF-TOKEN',token:'isolated'} }
    calls.push(cfg)
    return { status:200,data:{items:[{ id:calls.length }],total:2,nextCursor:calls.length===1?'1':null} }
  }
  t.after(() => { api.defaults.adapter = original; clearCsrf() })
  const ctl = new AbortController()
  const client = evaluationClient('qa',ctl.signal,{agentId:'a'})
  const data = await client.all('/assets/fixture', { agentId:'ignored', departmentId:'ignored' })
  assert.deepEqual(data,[{id:1},{id:2}])
  assert.equal(calls[0].method, 'post')
  assert.equal(calls[0].url, '/agent-eval/assets/fixture/query')
  assert.equal(calls[0].headers.get('X-CSRF-TOKEN'), 'isolated')
  assert.equal(calls[0].headers.has('Idempotency-Key'), false)
  assert.equal(calls[0].params, undefined)
  assert.deepEqual(JSON.parse(calls[0].data), { departmentId:'qa',agentId:'a' })
  assert.deepEqual(JSON.parse(calls[1].data), { departmentId:'qa',agentId:'a',cursor:'1' })
  const write = client.post('/cases', { agentId:'a' })
  await assert.rejects(client.post('/cases', { agentId:'a' }), /操作已提交/)
  await write
  assert.deepEqual(calls[2].params, { departmentId:'qa', agentId:'a' })
  assert.equal(calls[2].url,'/agent-eval/cases')
  assert.equal(calls[2].headers.get('X-CSRF-TOKEN'),'isolated')
  assert.match(calls[2].headers.get('Idempotency-Key'), /^[0-9a-f]{32}$/)
  const dict = await dictionary('执行方式',ctl.signal,true)
  assert.equal(dict.length,1)
  assert.equal(calls[3].url, '/dictionary-items/query')
  assert.deepEqual(JSON.parse(calls[3].data),{type:'执行方式',includeDisabled:true})
  ctl.abort()
  await assert.rejects(client.put('/revisions/r',{}))
  assert.equal(calls.length,4)
})

test('业务角色标识忽略大小写且创建后不可修改，名称和标识分别提示冲突', () => {
  const original = { code: 'QA', name: '测试' }
  const roles = [original, { code: 'PM', name: 'Owner' }]
  const check = (name, code, editing = false) => roleValidation(name, code, roles, editing ? original : undefined)
  assert.deepEqual(check(' 评测执行人 ', ' run_2 '), { name: '', code: '' })
  assert.deepEqual(check('测试', 'QA', true), { name: '', code: '' })
  assert.deepEqual(check('质量保障', 'QA', true), { name: '', code: '' })
  assert.match(check('测试', 'qa', true).code, /不可修改/)
  assert.match(check('OWNER', 'QA', true).name, /已存在/)
  assert.match(check('系统管理员', 'admin').name, /单独授予/)
  assert.match(check('测试', ' qa ').name, /已存在/)
  assert.match(check('测试', ' qa ').code, /已存在/)
  for (const code of ['', '01', '_x', '公司', 'A-B', 'Aß', 'A'.repeat(17)]) assert(check('资产编辑', code).code)
  for (const name of ['', '名'.repeat(41)]) assert(check(name, 'role').name)
})

test('管理员只改岗位时不提交隐藏的部门或管理员标志', () => {
  const original = { roleCode: 'DEV', adminFlag: true, departmentIds: ['platform'] }
  const changed = { ...original, roleCode: 'QA_LEAD', departmentIds: [] }
  assert.deepEqual(userAccessChanges(changed, original), { roleCode: 'QA_LEAD' })
  assert.deepEqual(userAccessChanges({ ...changed, adminFlag: false }, original),
    { roleCode: 'QA_LEAD', adminFlag: false, departmentIds: [] })
})

test('普通成员明确修改部门时才提交部门范围', () => {
  const user = { roleCode: 'QA', adminFlag: false, departmentIds: ['qa', 'product'] }
  assert.deepEqual(userAccessChanges({ ...user, departmentIds: ['product','qa'] }, user), { roleCode: 'QA' })
  assert.deepEqual(userAccessChanges({ ...user, departmentIds: ['qa'] }, user), { roleCode: 'QA', departmentIds: ['qa'] })
  assert.deepEqual(userAccessChanges({ ...user, adminFlag: true }, user), { roleCode: 'QA', adminFlag: true })
})
