import axios from 'axios'

export type Row = Record<string, any>
export interface Page { items: Row[]; total: number; page: number; pageSize: number }
export const api = axios.create({ baseURL: import.meta.env?.VITE_API_BASE_URL || '/api', timeout: 20000, withCredentials: true })
let csrf: { headerName: string; token: string } | null = null
export function clearCsrf() { csrf = null }
export async function refreshCsrf() { csrf = (await api.get('/auth/csrf')).data }
api.interceptors.request.use(async config => {
  if (!['get', 'head', 'options'].includes(config.method || 'get')) {
    if (!csrf) await refreshCsrf()
    if (csrf) config.headers.set(csrf.headerName, csrf.token)
  }
  return config
})
api.interceptors.response.use(response => response, async error => {
  if (error.response?.status === 401) clearCsrf()
  // Initial session checks are handled by the route guard, without retries or redirects.
  if (error.config?.url === '/auth/me') return Promise.reject(error)
  if (error.response?.status === 403 && error.response?.data?.code === 'FORBIDDEN' && !error.config?._csrfRetried) {
    error.config._csrfRetried = true
    await refreshCsrf()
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
export const roleName = (value: string) => ({ DEV: '研发', QA: '测试', PM: '产品' }[value] || value)
export const statusName = (value: string) => ({ QUEUED: '等待执行', RUNNING: '执行中', CANCELLING: '停止中', CANCELLED: '已停止', SUCCESS: '成功', FAILED: '失败', PARTIAL_FAILED: '部分失败', SKIPPED: '已跳过', INTERRUPTED: '已中断' }[value] || value)
export const statusType = (value: string) => value === 'SUCCESS' ? 'success' : ['FAILED', 'PARTIAL_FAILED', 'INTERRUPTED'].includes(value) ? 'danger' : value === 'RUNNING' ? 'primary' : 'info'
