import type { Environment, Execution, Scene, VersionRef } from './model.ts'

export const methods = ['GET', 'POST', 'PUT', 'PATCH', 'DELETE'] as const
export type Target = { baseUrl: string; timeoutMs: number }
export type ApiCase = {
  name: string
  method: typeof methods[number]
  path: string
  expectedStatus: number
  body: string
  defaults?: Variables
}
export type Observation = VersionRef & {
  actualStatus: number | null
  durationMs: number
  failure: 'NETWORK' | 'TIMEOUT' | null
}
export type CaseResult = Omit<Observation, 'durationMs'> & Omit<ApiCase, 'body' | 'defaults'> & {
  serviceId: string; serviceName: string; durationMs: number | null
}
type LocalResult = Omit<ApiCase, 'body' | 'defaults'> & {
  actualStatus: number | null
  durationMs: number
  failure: 'NETWORK' | 'TIMEOUT' | null
  error: string
}
type Variables = Record<string, string>
type Preview = ApiCase & { url: string }
const invalidText = /[\x00-\x1f\x7f\ud800-\udfff]/u

// Check raw segments before URL normalizes dot segments or treats backslashes as slashes.
function safePath(path: string) {
  try {
    return path.split('/').every(part => {
      const decoded = decodeURIComponent(part)
      return decoded !== '.' && decoded !== '..' && !/[/\\\x00-\x1f\x7f]|%[\da-f]{2}/i.test(decoded)
    })
  } catch {
    return false
  }
}

function baseAddress(value: string) {
  const parts = /^https?:\/\/([^/?#@]+)(\/[^?#]*)?$/i.exec(value)
  if (!parts || parts[1].includes('%') || /[\s\\{}]/.test(value) || invalidText.test(value) ||
    !safePath(parts[2] || '') || !URL.canParse(value)) {
    throw new Error('前置 URL 需为有效的 HTTP 或 HTTPS 地址，不能包含账号、密码、占位符、查询参数或片段')
  }
  const url = new URL(value)
  if (url.port === '0') throw new Error('前置 URL 端口无效')
  return url.href.replace(/\/$/, '')
}

function checkPath(path: string) {
  if (!path.startsWith('/') || path.startsWith('//') || /[\s\\#]/.test(path) || invalidText.test(path) ||
    !safePath(path.split('?')[0])) {
    throw new Error('请求路径须以单个 / 开头，不能包含空格、片段或越级路径')
  }
}

export function requestUrl(baseUrl: string, path: string): string {
  checkPath(path)
  return new URL(baseAddress(baseUrl) + path).href
}

export function validateTarget(target: Target) {
  if (target.baseUrl.length > 500) throw new Error('前置 URL 最多 500 个字符')
  baseAddress(target.baseUrl)
  if (!Number.isInteger(target.timeoutMs) || target.timeoutMs < 1000 || target.timeoutMs > 60000) {
    throw new Error('超时时间应为 1000 至 60000 毫秒的整数')
  }
}

export function validateVariables(variables: Variables) {
  if (!variables || typeof variables !== 'object' || Array.isArray(variables)) throw new Error('环境参数应为键值对象')
  if (Object.keys(variables).length > 50) throw new Error('每个环境最多配置 50 项参数')
  for (const [key, value] of Object.entries(variables)) {
    if (!/^[A-Za-z_][A-Za-z0-9_]{0,63}$/.test(key)) throw new Error('参数名应以字母或下划线开头，限 64 个英文字母、数字和下划线')
    if (typeof value !== 'string' || !value.trim() || [...value].length > 500 || invalidText.test(value)) {
      throw new Error('参数 ' + key + ' 的值应为 1 至 500 个有效字符')
    }
  }
}

const placeholder = /\{\{([A-Za-z_][A-Za-z0-9_]{0,63})\}\}/g

// Validate the JSON tree, then rewrite only string tokens. Parsing and re-stringifying
// the whole object would round long numeric order IDs, even those without variables.
function renderBody(body: string, fill: (value: string) => string) {
  try {
    JSON.parse(body)
  } catch {
    throw new Error('请求体应为有效的 JSON，占位符只能写在字符串值内')
  }
  return body.replace(/"(?:\\.|[^"\\])*"/g, (token, index) => {
    const value: string = JSON.parse(token)
    if (!/\{\{|\}\}/.test(value)) return token
    if (/^\s*:/.test(body.slice(index + token.length))) throw new Error('JSON 字段名不能使用占位符')
    return JSON.stringify(fill(value))
  })
}

function renderStep(item: ApiCase, names: Set<string>, variables?: Variables) {
  if (!item.name.trim() || item.name.length > 80 || invalidText.test(item.name)) throw new Error('名称应为 1 至 80 个有效字符')
  if (!methods.includes(item.method)) throw new Error('请求方法无效')
  if (!Number.isInteger(item.expectedStatus) || item.expectedStatus < 200 || item.expectedStatus > 599) {
    throw new Error('预期状态码应为 200 至 599 的整数')
  }
  if (item.path.length > 500) throw new Error('请求路径最多 500 个字符')
  if (item.body.length > 4096 || /[\ud800-\udfff]/u.test(item.body)) throw new Error('请求体最多 4096 个有效字符')
  if (item.body && (item.method === 'GET' || item.method === 'DELETE')) throw new Error('请求方法不支持请求体')

  const missing = new Set<string>()
  function fill(template: string, encode = false) {
    const rest = template.replace(placeholder, '')
    if ((encode ? /[{}]/ : /\{\{|\}\}/).test(rest)) throw new Error('参数占位符格式错误，请用 {{orderId}}')
    return template.replace(placeholder, (_, key: string) => {
      names.add(key)
      if (!variables) return 'sample' // Check the template before any environment exists.
      if (!Object.hasOwn(variables, key)) {
        missing.add(key)
        return 'sample'
      }
      return encode ? encodeURIComponent(variables[key]) : variables[key]
    })
  }

  const at = item.path.indexOf('?')
  const route = fill(at < 0 ? item.path : item.path.slice(0, at), true)
  const query = at < 0 ? '' : '?' + item.path.slice(at + 1).split('&').map(pair => {
    const split = pair.indexOf('=')
    if (/[{}]/.test(split < 0 ? pair : pair.slice(0, split))) throw new Error('查询参数名不能使用占位符')
    return split < 0 ? pair : pair.slice(0, split + 1) + fill(pair.slice(split + 1), true)
  }).join('&')
  const body = item.body ? renderBody(item.body, fill) : ''
  if (missing.size) throw new Error('缺少参数 ' + [...missing].join('、'))
  return { path: route + query, body }
}

function prepare(cases: ApiCase[], env?: Target & { variables: Variables }) {
  if (env) {
    validateTarget(env)
    validateVariables(env.variables)
  }
  if (cases.length < 1 || cases.length > 30) throw new Error('每个场景应包含 1 至 30 条用例')
  const names = new Set<string>()
  const steps: Preview[] = []
  const errors: string[] = []
  for (const [index, item] of cases.entries()) {
    try {
      const keys = parameterNames(item)
      validateDefaults(item, keys)
      keys.forEach(key => names.add(key))
      const { path, body } = renderStep(item, names, env && { ...item.defaults, ...env.variables })
      if (env) steps.push({ ...item, url: requestUrl(env.baseUrl, path), body })
      else checkPath(path)
    } catch (cause) {
      errors.push('第 ' + (index + 1) + ' 条用例 · ' + (cause instanceof Error ? cause.message : '请求无效'))
    }
  }
  if (errors.length) throw new Error(errors.join('\n'))
  return { names: [...names].sort(), steps }
}

export function requiredVariables(cases: ApiCase[]) {
  return prepare(cases).names
}

export function validateCases(cases: ApiCase[], target?: Target) {
  if (target) validateTarget(target)
  prepare(cases)
}

export function previewCases(cases: ApiCase[], env: Target & { variables: Variables }) {
  return prepare(cases, env).steps
}

export function parameterNames(item: ApiCase) {
  const names = new Set<string>()
  const { path } = renderStep(item, names)
  checkPath(path)
  if (names.size > 50) throw new Error('一条用例最多引用 50 个不同参数')
  return [...names]
}

function validateDefaults(item: ApiCase, keys: string[]) {
  if (item.defaults === undefined) return
  validateVariables(item.defaults)
  if (Object.keys(item.defaults).some(name => !keys.includes(name))) throw new Error('默认值包含未引用的参数')
}

export function parameterValues(item: ApiCase, env: Environment, serviceId: string) {
  const config = env.serviceConfigs?.[serviceId]
  const baseUrl = config?.baseUrl || env.baseUrl
  const values: Variables = Object.create(null)
  const sources: Variables = Object.create(null)
  for (const [source, layer] of [
    ['用例默认', item.defaults], ['环境公共', env.variables], ['服务专属', config?.variables],
  ] as const) {
    if (layer === undefined) continue
    validateVariables(layer)
    for (const [name, value] of Object.entries(layer)) {
      values[name] = value
      sources[name] = source
    }
  }
  return { values, sources, baseUrl }
}

export function resolveRequest(item: ApiCase, env: Environment, serviceId: string) {
  const config = parameterValues(item, env, serviceId)
  validateTarget({ baseUrl: config.baseUrl, timeoutMs: env.timeoutMs })
  validateDefaults(item, parameterNames(item))
  const { path, body } = renderStep(item, new Set(), config.values)
  return { ...config, body, url: requestUrl(config.baseUrl, path) }
}

// Snapshot only the selected environment. Fully preflight all services before allocating a run.
export function prepareExecution(scene: Scene, environmentId: string) {
  const env = scene.environments.find(e => e.id === environmentId)
  if (!env || env.departmentId !== scene.departmentId || env.businessLineId !== scene.businessLineId) {
    throw new Error('请选择当前业务线下的一个环境')
  }
  if (!scene.cases.length || scene.cases.length > 30) throw new Error('场景需包含 1 至 30 条用例')
  const seen = new Set<string>()
  const steps = scene.cases.map((item, i) => {
    if (!item.caseId || !item.serviceId || !Number.isInteger(item.versionNo) || item.versionNo < 1 ||
        seen.has(item.caseId)) throw new Error('请确认用例均已生效且不重复')
    seen.add(item.caseId)
    try {
      const { url, body } = resolveRequest(item, env, item.serviceId)
      return { ...item, url, body }
    } catch (cause) {
      throw new Error(`${env.name} · 第 ${i+1} 条用例 · ${item.serviceName} · ` +
        (cause instanceof Error ? cause.message : '请求无效'))
    }
  })
  return {
    sceneId: scene.id, sceneRevision: scene.revision, environmentId,
    environmentRevision: env.revision, timeoutMs: env.timeoutMs, steps,
  }
}
export type ExecutionPlan = ReturnType<typeof prepareExecution>

export function startPayload(plan: ExecutionPlan, requestId: string) {
  const { sceneRevision, environmentId, environmentRevision } = plan
  const expectedVersions = plan.steps.map(({ caseId, versionNo }) => ({ caseId, versionNo }))
  return { requestId, sceneRevision, environmentId, environmentRevision, expectedVersions }
}

export function matchesExecution(plan: ExecutionPlan, started: Execution) {
  return !!started.id && started.replayed === false && started.state === 'RUNNING' &&
    Array.isArray(started.versions) && started.versions.length === plan.steps.length &&
    started.versions.every((version, i) =>
      version.caseId === plan.steps[i].caseId && version.versionNo === plan.steps[i].versionNo)
}

export async function executePlan(plan: ExecutionPlan, signal: AbortSignal, onProgress?: (index: number) => void) {
  signal.throwIfAborted()
  const results = await execute(plan.steps, plan.timeoutMs, signal, onProgress)
  return results.map(({ actualStatus, durationMs, failure }, index): Observation => {
    const { caseId, versionNo } = plan.steps[index]
    return { caseId, versionNo, actualStatus, durationMs, failure }
  })
}

export async function runCases(
  cases: ApiCase[], target: Target & { variables?: Variables }, signal: AbortSignal, onProgress?: (index: number) => void,
): Promise<LocalResult[]> {
  signal.throwIfAborted()
  return execute(previewCases(cases, { ...target, variables: target.variables ?? {} }), target.timeoutMs, signal, onProgress)
}

async function execute(steps: Preview[], timeoutMs: number, signal: AbortSignal, onProgress?: (index: number) => void) {
  const results: LocalResult[] = []
  for (const [index, { name, method, path, expectedStatus, url, body }] of steps.entries()) {
    onProgress?.(index)
    signal.throwIfAborted()
    const timeout = new AbortController()
    const timer = setTimeout(() => timeout.abort(), timeoutMs)
    const start = performance.now()
    let actualStatus = null
    let error = ''
    let failure: CaseResult['failure'] = null
    try {
      const response = await fetch(url, {
        method, signal: AbortSignal.any([signal, timeout.signal]), credentials: 'omit',
        referrerPolicy: 'no-referrer', cache: 'no-store', redirect: 'error',
        ...(body ? { body, headers: { 'Content-Type': 'application/json' } } : {}),
      })
      actualStatus = response.status
      void response.body?.cancel().catch(() => {})
      if (actualStatus !== expectedStatus) error = '预期状态码 ' + expectedStatus + '，实际 ' + actualStatus
    } catch {
      failure = timeout.signal.aborted ? 'TIMEOUT' : 'NETWORK'
      error = failure === 'TIMEOUT' ? '请求超时' : '请求失败，请检查网络、跨域权限或重定向'
    } finally {
      clearTimeout(timer)
    }
    signal.throwIfAborted()
    const durationMs = Math.round(performance.now() - start)
    results.push({ name, method, path, expectedStatus, actualStatus, durationMs, failure, error })
  }
  return results
}
