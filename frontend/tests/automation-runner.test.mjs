import assert from 'node:assert/strict'
import test from 'node:test'
import {
  methods, previewCases, requestUrl, requiredVariables, prepareExecution, executePlan, runCases, resolveRequest,
  startPayload, matchesExecution, validateCases, validateTarget,
} from '../src/automation/runner.ts'

const target = { baseUrl: 'https://test.example/api/v1/', timeoutMs: 1000 }
const entry = { name: '列表', method: 'GET', path: '/items', expectedStatus: 200, body: '' }

test('前置 URL 保留路径前缀，查询值和中文按 URL 规则处理', () => {
  assert.equal(requestUrl(target.baseUrl, '/items?q=中文&next=%2Fok'), 'https://test.example/api/v1/items?q=%E4%B8%AD%E6%96%87&next=%2Fok')
  assert.equal(requestUrl('http://localhost:6173/api', '/health'), 'http://localhost:6173/api/health')
  assert.equal(requestUrl('https://test.example', '/'), 'https://test.example/')
})

test('拒绝无效前置地址、越界路径及隐藏的路径分隔符', () => {
  for (const baseUrl of ['ftp://host', 'https://', 'https:///host', 'https://host:xyz', 'http://host:0', 'https://%61.com',
    'http://user:pass@host', 'https://host?', 'https://host#', 'https://host/v1/../v2', 'https://host\\a']) {
    assert.throws(() => validateTarget({ ...target, baseUrl }), /前置 URL/)
  }
  for (const path of ['orders', 'https://other', '//other', '/\\other', '/items#hash', '/..', '/%2E%2E/admin',
    '/items/../admin', '/items/%252e%252e', '/%5cother', '/%2fother', '/a\nb', '/%zz']) {
    assert.throws(() => requestUrl(target.baseUrl, path), /路径/)
  }
})

test('校验超时、用例数量、请求方法、状态码和 JSON 请求体', () => {
  for (const timeoutMs of [999, 60001, 1100.5, NaN]) assert.throws(() => validateTarget({ ...target, timeoutMs }), /超时/)
  validateCases(Array(30).fill(entry), { ...target, timeoutMs: 60000 })
  for (const cases of [[], Array(31).fill(entry)]) assert.throws(() => validateCases(cases, target), /用例/)
  for (const patch of [{ name: '   ' }, { name: 'a'.repeat(81) }, { method: 'TRACE' }, { path: '' },
    { path: '/' + 'a'.repeat(500) }, { expectedStatus: 199 }, { expectedStatus: 600 }, { expectedStatus: 200.5 },
    { body: '{}' }, { method: 'DELETE', body: '{}' }, { method: 'POST', body: 'wrong' },
    { method: 'POST', body: JSON.stringify('a'.repeat(4095)) }]) {
    assert.throws(() => validateCases([entry, { ...entry, ...patch }], target), /第 2 条/)
  }
  for (const method of methods) validateCases([{ ...entry, method, expectedStatus: 599 }], target)
  for (const method of ['POST', 'PUT', 'PATCH']) validateCases([{ ...entry, method, body: '{"id":2}' }], target)
})

test('先校验整个场景，失败时不发任何请求', async t => {
  const fetch = t.mock.method(globalThis, 'fetch', async () => ({ status: 200 }))
  await assert.rejects(runCases([entry, { ...entry, path: '//bad' }], target, new AbortController().signal), /路径/)
  assert.equal(fetch.mock.callCount(), 0)
})

test('用例串行执行且失败后继续，报告仅保留状态和耗时', async t => {
  const progress = []
  const calls = []
  let active = 0
  t.mock.method(globalThis, 'fetch', async (url, init) => {
    calls.push({ url, init, active: ++active })
    await Promise.resolve()
    active--
    if (calls.length === 2) throw new TypeError('Failed to fetch')
    return { status: calls.length === 1 ? 404 : 201 }
  })
  const create = { ...entry, name: '创建', method: 'POST', expectedStatus: 201, body: '{"id":2}' }
  const results = await runCases([entry, entry, create], target, new AbortController().signal, i => progress.push(i))
  assert.deepEqual(progress, [0, 1, 2])
  assert.equal(calls.length, 3)
  for (const { url, init, active } of calls) {
    assert.equal(active, 1)
    assert.equal(url, 'https://test.example/api/v1/items')
    assert.equal(init.credentials, 'omit')
    assert.equal(init.referrerPolicy, 'no-referrer')
    assert.equal(init.cache, 'no-store')
    assert.equal(init.redirect, 'error')
  }
  assert.equal(calls[0].init.body, undefined)
  assert.equal(calls[2].init.method, 'POST')
  assert.equal(calls[2].init.body, create.body)
  assert.equal(new Headers(calls[2].init.headers).get('Content-Type'), 'application/json')
  assert.deepEqual(results.map(r => r.actualStatus), [404, null, 201])
  assert.deepEqual(results.map(r => r.failure), [null, 'NETWORK', null])
  assert.match(results[0].error, /404/)
  assert.match(results[1].error, /网络/)
  assert.equal(results[2].error, '')
  assert.ok(results.every(r => r.durationMs >= 0 && !('body' in r)))
})

function pendingFetch(_url, { signal }) {
  return new Promise((_resolve, reject) => signal.addEventListener('abort', () => reject(signal.reason), { once: true }))
}

test('单次超时只影响该用例', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  let first = true
  t.mock.method(globalThis, 'fetch', async (url, init) => {
    if (!first) return { status: 200 }
    first = false
    return pendingFetch(url, init)
  })
  const pending = runCases([entry, entry], target, new AbortController().signal)
  t.mock.timers.tick(1000)
  const [result, next] = await pending
  assert.match(result.error, /超时/)
  assert.equal(result.failure, 'TIMEOUT')
  assert.equal(result.actualStatus, null)
  assert.equal(next.error, '')
  assert.equal(next.actualStatus, 200)
})

test('取消会停止进行中的请求，跳过后续用例', async t => {
  const fetch = t.mock.method(globalThis, 'fetch', pendingFetch)
  const controller = new AbortController()
  const pending = runCases([entry, entry], target, controller.signal)
  controller.abort()
  await assert.rejects(pending, { name: 'AbortError' })
  await assert.rejects(runCases([entry], target, controller.signal), { name: 'AbortError' })
  assert.equal(fetch.mock.callCount(), 1)
})

const dev = {
  ...target, id: 'dev', departmentId: 'd', businessLineId: 'order', name: 'DEV', revision: 1,
  variables: { id: '1001', tenant: 'dev-shop' },
}
const uat = {
  ...dev, id: 'uat', name: 'UAT', revision: 2, baseUrl: 'https://uat.example/api', timeoutMs: 2000,
  variables: { id: '2002', tenant: 'uat-shop' },
}
const scene = {
  id: 's', revision: 3, businessLineId: 'order', departmentId: 'd', environments: [dev, uat],
  cases: [
    { ...entry, path: '/orders/{{id}}?tenant={{tenant}}' },
    { ...entry, path: '/check', method: 'POST', body: '{"filters":[{"id":"{{id}}","tenant":"shop:{{tenant}}"}]}' },
  ],
}

test('仅在指定位置单次替换，独立编码路径和查询值，JSON 仅替换字符串值', () => {
  const variables = { id: '甲 #?&', tenant: 'a &b=+#/?"{{id}}' }
  assert.deepEqual(requiredVariables(scene.cases), ['id', 'tenant'])
  const [get, post] = previewCases(scene.cases, { ...dev, variables })
  assert.equal(get.url, 'https://test.example/api/v1/orders/' + encodeURIComponent(variables.id) +
    '?tenant=' + encodeURIComponent(variables.tenant))
  assert.deepEqual(JSON.parse(post.body), { filters: [{ id: variables.id, tenant: 'shop:' + variables.tenant }] })
  assert.equal(get.path, scene.cases[0].path)
  assert.match(scene.cases[1].body, /{{tenant}}/)
  const [escaped] = previewCases([{ ...entry, method: 'POST', body: '{"id":9007199254740993,"x":"{{id}}"}' }], dev)
  assert.match(escaped.body, /9007199254740993/)
})

test('拒绝非法占位符及占位符用于前置 URL、查询键、JSON 键或非字符串字段', () => {
  for (const baseUrl of ['https://{{host}}', 'https://example.test/{{prefix}}']) {
    assert.throws(() => validateTarget({ ...target, baseUrl }), /前置 URL/)
  }
  for (const path of ['/x?{{tenant}}=a', '/a?b=2&{{key}}', '/{{invalid-name}}', '/a?b={{1id}}',
    '/{{', '/a/{{id}', '/{{' + 'x'.repeat(65) + '}}']) {
    assert.throws(() => requiredVariables([{ ...entry, path }]), /第 1 条/)
  }
  for (const body of ['{"{{id}}":"x"}', '{"k":{{id}}}', '{"k":"{{bad-name}}"}']) {
    assert.throws(() => requiredVariables([{ ...entry, method: 'POST', body }]), /第 1 条/)
  }
})

test('渲染后再次验证路径，缺参按用例提示，不借用继承属性', () => {
  for (const id of ['.', '..', 'a/b', 'a\\b', '%2e%2e', '%2F']) {
    assert.throws(() => previewCases(scene.cases, { ...dev, variables: { ...dev.variables, id } }), /第 1 条.*路径/)
  }
  assert.throws(() => previewCases([{ ...entry, path: '/{{constructor}}' }], dev), /缺少参数.*constructor/)
  assert.throws(() => previewCases(scene.cases, { ...dev, variables: {} }), /第 1 条.*id.*tenant.*第 2 条.*id.*tenant/s)
})


function released() {
  const ready = structuredClone(scene)
  ready.cases = ready.cases.map((c,i)=>({...c,caseId:'case'+i,versionNo:i+1,serviceId:'s'+i,serviceName:'服务'+i}))
  ready.environments[0].serviceConfigs = {
    s0: { baseUrl:'https://orders.example/v2', variables:{tenant:'买 家'} },
    s1: { baseUrl:'https://payments.example', variables:{} },
  }
  return ready
}

test('参数按当前服务环境、公共环境、用例默认值取值，不跨环境混用', () => {
  const local = released()
  const step = { ...entry, path:'/orders/{{id}}?tenant={{tenant}}&channel={{channel}}',defaults:{channel:'web',tenant:'unused',id:'abc'} }
  const a = resolveRequest(step, local.environments[0], 's0')
  assert.equal(a.url, 'https://orders.example/v2/orders/1001?tenant=%E4%B9%B0%20%E5%AE%B6&channel=web')
  assert.equal(a.sources.channel,'用例默认')
  assert.equal(a.sources.id,'环境公共')
  assert.equal(a.sources.tenant,'服务专属')
  assert.equal(resolveRequest(step, local.environments[1],'s0').values.tenant,'uat-shop')
  assert.equal(resolveRequest(step, local.environments[0],'s1').values.tenant,'dev-shop')
  assert.throws(()=>resolveRequest({...step,defaults:{extra:'bad'}},local.environments[0],'s0'),/未引用/)
})
test('单环境预检，环境或用例无效时整场拦截', () => {
  for(const id of ['',[],['dev'],['dev','uat'],'other']) assert.throws(()=>prepareExecution(released(),id),/环境/)
  const local = released()
  local.environments[0].departmentId='foreign'
  assert.throws(()=>prepareExecution(local,'dev'),/环境/)
  const broken=released()
  broken.cases[1].path='/{{missing}}'
  assert.throws(()=>prepareExecution(broken,'dev'),/第 2 条.*服务1.*missing/)
  broken.cases[1].versionNo=0
  assert.throws(()=>prepareExecution(broken,'dev'),/生效/)
})
test('执行时使用预览锁定的请求和版本，回传内容无参数、模板和域名',async t=>{
  const local=released(),plan=prepareExecution(local,'dev')
  local.environments[0].serviceConfigs.s0.baseUrl='https://changed.example'
  local.cases[1].versionNo=9
  const urls=[]
  t.mock.method(globalThis,'fetch',async url=>{urls.push(url);return {status:200}})
  const observations=await executePlan(plan,new AbortController().signal)
  assert.equal(urls.length,2)
  assert.ok(urls[0].startsWith('https://orders.example/v2/'))
  assert.ok(urls[1].startsWith('https://payments.example/'))
  assert.deepEqual(observations.map(r=>r.versionNo),[1,2])
  assert.deepEqual(Object.keys(observations[0]).sort(),['actualStatus','caseId','durationMs','failure','versionNo'])
})

test('启动只提交版本与环境标识，重复、终态和错序响应均不能执行', () => {
  const plan = prepareExecution(released(), 'dev')
  const versions = [{ caseId: 'case0', versionNo: 1 }, { caseId: 'case1', versionNo: 2 }]
  assert.deepEqual(startPayload(plan, 'my-run'), {
    requestId: 'my-run', sceneRevision: 3, environmentId: 'dev', environmentRevision: 1,
    expectedVersions: versions,
  })
  const ok = { id: 'r1', state: 'RUNNING', replayed: false, versions }
  assert.equal(matchesExecution(plan, ok), true)
  for (const change of [{ id: '' }, { state: 'COMPLETED' }, { replayed: true }, { versions: [] },
    { versions: [...versions].reverse() }, { versions: [versions[0], { caseId: 'case1', versionNo: 3 }] }]) {
    assert.equal(matchesExecution(plan, { ...ok, ...change }), false)
  }
})
test('执行计划取消后不再发送下一条请求', async t => {
  const plan = prepareExecution(released(), 'dev')
  const controller = new AbortController()
  const send = t.mock.method(globalThis, 'fetch', async () => ({ status: 200 }))
  await assert.rejects(executePlan(plan, controller.signal, i => {
    if (i === 1) controller.abort()
  }), { name: 'AbortError' })
  assert.equal(send.mock.callCount(), 1)
})
