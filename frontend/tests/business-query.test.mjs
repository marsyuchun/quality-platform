import assert from 'node:assert/strict'
import test from 'node:test'
import { AxiosError, isCancel } from 'axios'
import { createPinia, setActivePinia } from 'pinia'
import { api, clearCsrf, query } from '../src/api/client.ts'
import { useAuth } from '../src/stores/auth.ts'

const csrfPath = '/auth/csrf'
const token = value => ({ headerName: 'X-CSRF-TOKEN', token: value })
const authHeader = config => config.headers.get('X-CSRF-TOKEN')
function reject(config, status, code) {
  throw new AxiosError('HTTP error', 'ERR_BAD_RESPONSE', config, undefined, { status, data: { code } })
}

// Keep Axios request transforms and interceptors in the test. Never open a network connection.
function transport(t, handle) {
  const original = api.defaults.adapter
  clearCsrf()
  const calls = []
  api.defaults.adapter = async config => {
    calls.push(config)
    return { status: 200, config, data: await handle(config) }
  }
  t.after(() => { api.defaults.adapter = original; clearCsrf() })
  return calls
}

test('并发业务查询只初始化一次 CSRF，中文、数组、布尔值和时间戳均以 JSON 发送', async t => {
  const calls = transport(t, cfg => cfg.url === csrfPath ? token('one') : { message: '查询成功' })
  const signal = new AbortController().signal
  const req = { departmentId: 'qa', status: ['进行中', '已关闭'], q: '项目一', summary: false, page: 1 }
  const report = { from: 1780000000000, to: 1780000001000 }
  const responses = await Promise.all([
    query('/requirements', { ...req, projectId: undefined }, { signal, timeout: 1234 }),
    query('/roles'), query('/automation/reports', report),
  ])
  assert.equal(responses[0].data.message, '查询成功')
  assert.deepEqual(calls.map(c => c.url), [csrfPath, '/requirements/query', '/roles/query', '/automation/reports/query'])
  assert.equal(calls[0].method, 'get')
  assert.equal(calls[1].signal, signal)
  assert.equal(calls[1].timeout, 1234)
  assert.deepEqual(calls.slice(1).map(c => JSON.parse(c.data)), [req, {}, report])
  for (const config of calls.slice(1)) {
    assert.equal(config.method, 'post')
    assert.equal(config.headers.get('Content-Type'), 'application/json')
    assert.equal(authHeader(config), 'one')
    assert.equal(config.params, undefined)
  }
})

test('并发校验失败共用一次刷新，较晚到达的旧令牌拒绝不会再刷新', async t => {
  let generation = 0
  const delayed = Promise.withResolvers()
  const calls = transport(t, async cfg => {
    if (cfg.url === csrfPath) return token('csrf-' + ++generation)
    if (authHeader(cfg) === 'csrf-1') {
      if (cfg.url === '/users/query') await delayed.promise
      reject(cfg, 403, 'FORBIDDEN')
    }
    return authHeader(cfg)
  })
  const late = query('/users')
  const fresh = await Promise.all([query('/roles'), query('/departments')])
  delayed.resolve()
  assert.deepEqual([...fresh, await late].map(r => r.data), ['csrf-2', 'csrf-2', 'csrf-2'])
  assert.equal(generation, 2)
  assert.equal(calls.length, 8)
})

test('只对 CSRF 拒绝重试一次，业务拒绝、冲突、网络超时均不重试或切换为 GET', async t => {
  let generation = 0
  const calls = transport(t, cfg => {
    if (cfg.url === csrfPath) return token('csrf-' + ++generation)
    if (cfg.url === '/projects/p/delete') return reject(cfg, 409, 'PROJECT_HAS_REQUIREMENTS')
    if (cfg.url === '/users/query') return reject(cfg, 403, 'ACCESS_DENIED')
    if (cfg.url === '/projects/q/delete') throw new AxiosError('timeout', 'ECONNABORTED', cfg)
    return reject(cfg, 403, 'FORBIDDEN')
  })
  await assert.rejects(query('/roles'), error => error.response.status === 403)
  await assert.rejects(query('/users'), error => error.response.status === 403)
  await assert.rejects(api.post('/projects/p/delete', { revision: 1 }), error => error.response.status === 409)
  await assert.rejects(api.post('/projects/q/delete', { revision: 1 }), { code: 'ECONNABORTED' })
  assert.deepEqual(calls.map(c => c.url), [csrfPath, '/roles/query', csrfPath, '/roles/query',
    '/users/query', '/projects/p/delete', '/projects/q/delete'])
  assert.ok(calls.every(cfg => cfg.url === csrfPath || cfg.method === 'post'))
})

test('取消等待令牌的一个查询不影响其他查询，初始化失败后可重新获取令牌', async t => {
  const started = Promise.withResolvers(), respond = Promise.withResolvers()
  let first = true
  const calls = transport(t, async cfg => {
    if (cfg.url !== csrfPath) return true
    if (first) { first = false; return reject(cfg, 503, 'SESSION_UNAVAILABLE') }
    started.resolve()
    return respond.promise
  })
  await assert.rejects(query('/projects'), error => error.response.status === 503)
  const ctl = new AbortController()
  const cancelled = query('/users', {}, { signal: ctl.signal })
  const ready = query('/roles')
  await started.promise
  ctl.abort()
  respond.resolve(token('two'))
  await assert.rejects(cancelled, isCancel)
  assert.equal((await ready).data, true)
  assert.deepEqual(calls.map(c => c.url), [csrfPath, csrfPath, '/roles/query'])
})

test('旧会话中迟到的 CSRF 响应不能覆盖新令牌或发出原请求', async t => {
  const started = Promise.withResolvers(), respond = Promise.withResolvers()
  let first = true
  const calls = transport(t, cfg => {
    if (cfg.url !== csrfPath) return authHeader(cfg)
    if (first) { first = false; started.resolve(); return respond.promise }
    return token('new')
  })
  const stale = query('/users')
  await started.promise
  clearCsrf()
  assert.equal((await query('/roles')).data, 'new')
  respond.resolve(token('old'))
  await assert.rejects(stale, isCancel)
  assert.equal((await query('/departments')).data, 'new')
  assert.deepEqual(calls.map(c => c.url), [csrfPath, csrfPath, '/roles/query', '/departments/query'])
})

test('登录后轮换令牌，旧请求的成功结果和 401 均不能影响新账号', async t => {
  setActivePinia(createPinia())
  const auth = useAuth()
  const respond = Promise.withResolvers()
  let generation = 0
  transport(t, async cfg => {
    if (cfg.url === csrfPath) return token('csrf-' + ++generation)
    if (cfg.url === '/auth/login') return { id: 'new' }
    if (authHeader(cfg) === 'csrf-1') {
      await respond.promise
      if (cfg.url === '/users/query') return reject(cfg, 401, 'SESSION_REVOKED')
    }
    return authHeader(cfg)
  })
  const stale = [query('/roles'), query('/users')]
  await auth.login('test', 'fake')
  respond.resolve()
  await Promise.all(stale.map(request => assert.rejects(request, isCancel)))
  assert.equal(auth.user.id, 'new')
  assert.equal((await query('/roles')).data, 'csrf-2')
  assert.equal(generation, 2)
})
