import assert from 'node:assert/strict'
import test from 'node:test'
import { AxiosError } from 'axios'
import { createPinia, setActivePinia } from 'pinia'
import { api, clearCsrf } from '../src/api/client.ts'
import { useAuth } from '../src/stores/auth.ts'

const user = { id: 'test', adminFlag: false, mustChangePassword: false }

// Keep the real Axios interceptors. Replace the transport so no request leaves this process.
function session(t, ...replies) {
  setActivePinia(createPinia())
  const adapter = api.defaults.adapter
  const requests = []
  api.defaults.adapter = async config => {
    requests.push(config)
    const reply = await replies.shift()
    if (reply instanceof AxiosError) throw reply
    if (typeof reply === 'number') {
      const response = { status: reply, data: { code: reply === 403 ? 'FORBIDDEN' : '' } }
      throw new AxiosError('HTTP error', 'ERR_BAD_RESPONSE', config, undefined, response)
    }
    return { status: 200, config, data: reply }
  }
  t.after(() => { api.defaults.adapter = adapter; clearCsrf() })
  return { auth: useAuth(), requests }
}

test('401 将初次校验标记为未登录，保留摘要查询和 20 秒超时', async t => {
  const { auth, requests } = session(t, 401)
  await auth.load()
  assert.equal(auth.initialized, true)
  assert.equal(auth.user, null)
  assert.equal(requests.length, 1)
  assert.equal(requests[0].url, '/auth/me')
  assert.deepEqual(requests[0].params, { summary: true })
  assert.equal(requests[0].timeout, 20000)
})

for (const failure of [
  new AxiosError('timeout', 'ECONNABORTED'), new AxiosError('network', 'ERR_NETWORK'),
  403, 500, 503, null, '<html>gateway</html>',
]) {
  test('校验异常时保持未确认状态，手动重试后恢复登录 · ' + failure, async t => {
    const { auth, requests } = session(t, failure, user)
    await auth.load()
    assert.equal(auth.initialized, false)
    assert.equal(auth.user, null)
    assert.equal(requests.length, 1)
    await auth.load()
    assert.equal(auth.initialized, true)
    assert.deepEqual(auth.user, user)
    assert.deepEqual(requests.map(request => request.url), ['/auth/me', '/auth/me'])
  })
}

test('服务恢复时若会话已经过期，按 401 重新判断', async t => {
  const { auth } = session(t, 503, 401)
  await auth.load()
  assert.equal(auth.initialized, false)
  await auth.load()
  assert.equal(auth.initialized, true)
  assert.equal(auth.user, null)
})

const token = { headerName: 'X-CSRF-TOKEN', token: 'test' }
const head = { id: 'head', name: '总部', parentId: null }
const team = { id: 'team', name: '业务部门', parentId: 'head' }

test('部门就绪前先恢复有权访问的历史选择，撤权后改用首个可用部门', async t => {
  const storage = Object.getOwnPropertyDescriptor(globalThis, 'localStorage')
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: {
    getItem: key => key === 'qa-diamond.department.test' ? team.id : null,
  } })
  t.after(() => {
    if (storage) Object.defineProperty(globalThis, 'localStorage', storage)
    else delete globalThis.localStorage
  })
  const { auth } = session(t, user, token, [head, team], [head])
  await auth.load()
  assert.equal(auth.departmentsReady, false)
  await auth.loadDepartments()
  assert.equal(auth.departmentsReady, true)
  assert.equal(auth.activeDepartment.id, team.id)
  const pending = auth.loadDepartments()
  assert.equal(auth.departmentsReady, false)
  await pending
  assert.equal(auth.activeDepartment.id, head.id)
  assert.equal(auth.departmentsReady, true)
  auth.clear()
  assert.equal(auth.departmentsReady, false)
  assert.equal(auth.activeDepartment, undefined)
})

test('部门请求失败或数据不合法时暂停查询，普通用户重试返回空列表后可查公共需求', async t => {
  const { auth } = session(t, user, token, 503, [{}], [])
  await auth.load()
  for (let i = 0; i < 2; i++) {
    await auth.loadDepartments()
    assert.equal(auth.departmentsReady, false)
    assert.ok(auth.departmentError)
  }
  await auth.loadDepartments()
  assert.equal(auth.departmentsReady, true)
  assert.equal(auth.activeDepartment, undefined)
  assert.equal(auth.departmentError, '')
})

test('管理员缺少总部时不能将空列表当作部门就绪', async t => {
  const { auth } = session(t, { ...user, adminFlag: true }, token, [])
  await auth.load()
  await auth.loadDepartments()
  assert.equal(auth.departmentsReady, false)
  assert.match(auth.departmentError, /总部/)
})

test('会话清除后迟到的部门响应不能恢复就绪状态', async t => {
  const delayed = Promise.withResolvers()
  const { auth, requests } = session(t, user, token, delayed.promise)
  await auth.load()
  const pending = auth.loadDepartments()
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(requests.at(-1).url, '/departments/query')
  auth.clear()
  assert.equal(requests.at(-1).signal.aborted, true)
  delayed.resolve([head])
  await pending
  assert.equal(auth.departmentsReady, false)
  assert.equal(auth.departmentLoading, false)
  assert.equal(auth.departmentError, '')
  assert.deepEqual(auth.departments, [])
})
