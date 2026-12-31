import axios, { type AxiosRequestConfig } from 'axios'

export type Row = Record<string, any>
export interface Page { items: Row[]; total: number; page: number; pageSize: number }
export const api = axios.create({ baseURL: import.meta.env?.VITE_API_BASE_URL || '/api', timeout: 20000, withCredentials: true })

export function query<T = Row>(path: string, params: Record<string, unknown> = {}, config?: AxiosRequestConfig) {
  return api.post<T>(path + '/query', params, config)
}
export function isNotFound(error: unknown) {
  return axios.isAxiosError(error) && error.response?.status === 404
}

type Csrf = { headerName: string; token: string }
let csrf: Csrf | undefined
let refreshing: Promise<void> | undefined
// Axios copies defaults when a request is made, before async interceptors or retries run.
const session = Object.assign(api.defaults, { _sessionEpoch: 0 })
function requireCurrent(config?: AxiosRequestConfig & { _sessionEpoch?: number }) {
  if (config && config._sessionEpoch !== session._sessionEpoch) throw new axios.CanceledError('会话已切换')
}
export function clearCsrf() {
  session._sessionEpoch++
  csrf = undefined
  refreshing = undefined
}
export function refreshCsrf() {
  if (refreshing) return refreshing
  const epoch = session._sessionEpoch
  refreshing = api.get<Csrf>('/auth/csrf').then(({ data }) => {
    if (epoch !== session._sessionEpoch) throw new axios.CanceledError('会话已切换')
    if (!data?.headerName || !data.token) throw new Error('请求校验令牌无效')
    csrf = data
  }).finally(() => {
    if (epoch === session._sessionEpoch) refreshing = undefined
  })
  return refreshing
}
const needsCsrf = (method?: string) => !['get', 'head', 'options'].includes(method || 'get')
api.interceptors.request.use(async config => {
  requireCurrent(config)
  if (needsCsrf(config.method)) {
    if (!csrf) await refreshCsrf()
    requireCurrent(config)
    if (!csrf) throw new Error('请求校验令牌无效')
    config.headers.set(csrf.headerName, csrf.token)
  }
  return config
})
api.interceptors.response.use(response => {
  requireCurrent(response.config)
  return response
}, async error => {
  requireCurrent(error.config)
  if (error.response?.status === 401) clearCsrf()
  // Initial session checks are handled by the route guard, without retries or redirects.
  if (error.config?.url === '/auth/me') return Promise.reject(error)
  if (error.response?.status === 403 && error.response?.data?.code === 'FORBIDDEN'
    && needsCsrf(error.config?.method) && !error.config._csrfRetried && !error.config.signal?.aborted) {
    error.config._csrfRetried = true
    // A parallel request may already have replaced the rejected token.
    if (csrf && error.config.headers.get(csrf.headerName) === csrf.token) csrf = undefined
    return api.request(error.config)
  }
  if (error.response?.status === 401 && error.config?.url !== '/auth/login') window.dispatchEvent(new Event('session-expired'))
  if (error.response?.data?.code === 'PASSWORD_CHANGE_REQUIRED') window.dispatchEvent(new Event('password-required'))
  return Promise.reject(error)
})
export function explain(error: any) { return error.response?.data?.message || (error.code === 'ECONNABORTED' ? '请求超时，请稍后重试' : '服务连接失败，请检查后端是否启动') }
export async function action<T>(work: () => Promise<T>, success = ''): Promise<T | undefined> {
  const { ElMessage } = await import('../ui')
  try { const result = await work(); if (success) ElMessage.success(success); return result }
  catch (error) { ElMessage.error(explain(error)); return undefined }
}
export const time = (value?: number | null) => value ? new Date(value).toLocaleString('zh-CN', { hour12: false }) : '—'
export const roleName = (value: string) => value || '—'
export const statusName = (value: string) => ({ QUEUED: '等待执行', RUNNING: '执行中', CANCELLING: '停止中', CANCELLED: '已停止', SUCCESS: '成功', FAILED: '失败', PARTIAL_FAILED: '部分失败', SKIPPED: '已跳过', INTERRUPTED: '已中断' }[value] || value)
export const statusType = (value: string) => value === 'SUCCESS' ? 'success' : ['FAILED', 'PARTIAL_FAILED', 'INTERRUPTED'].includes(value) ? 'danger' : value === 'RUNNING' ? 'primary' : 'info'
