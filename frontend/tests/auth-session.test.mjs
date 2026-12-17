import assert from 'node:assert/strict'
import test from 'node:test'
import { AxiosError } from 'axios'
import { createPinia, setActivePinia } from 'pinia'
import { api } from '../src/api/client.ts'
import { useAuth } from '../src/stores/auth.ts'

const user = { id: 'test', adminFlag: false, mustChangePassword: false }

// Keep the real Axios interceptors. Replace the transport so no request leaves this process.
function session(t, ...replies) {
  setActivePinia(createPinia())
  const adapter = api.defaults.adapter
  const requests = []
  api.defaults.adapter = async config => {
    requests.push(config)
    const reply = replies.shift()
    if (reply instanceof AxiosError) throw reply
    if (typeof reply === 'number') {
      const response = { status: reply, data: { code: reply === 403 ? 'FORBIDDEN' : '' } }
      throw new AxiosError('HTTP error', 'ERR_BAD_RESPONSE', config, undefined, response)
    }
    return { status: 200, data: reply }
  }
  t.after(() => { api.defaults.adapter = adapter })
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
