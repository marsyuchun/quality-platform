import { api, query } from '../api/client.ts'
import type { DictEntry, List, Row } from './model.ts'

export function writeHeaders() {
  const id = Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join('')
  return { 'Idempotency-Key': id, 'Content-Type': 'application/json' }
}
export async function dictionary(type: string, signal: AbortSignal, includeDisabled = false): Promise<DictEntry[]> {
  const { data } = await query<List<DictEntry> | DictEntry[]>('/dictionary-items',
    includeDisabled ? { type, includeDisabled } : { type }, { signal })
  return Array.isArray(data) ? data : data.items
}

// Bind every resource request to the mounted workspace, including individual revision and trial links.
export function evaluationClient(departmentId: string, signal: AbortSignal, scope?: { agentId: string }) {
  const url = '/agent-eval'
  const context = scope ? { departmentId, agentId: scope.agentId } : { departmentId }
  const pending = new Set<string>()
  async function get<T = Row>(path: string, params: Row = {}): Promise<T> {
    return (await query<T>(url + path, { ...params, ...context }, { signal })).data
  }
  async function save<T>(method: 'post' | 'put', path: string, data: unknown) {
    const payload = JSON.stringify(data)
    const key = method + path + payload
    if (pending.has(key)) throw new Error('操作已提交，请等待处理完成')
    pending.add(key)
    try {
      return (await api.request<T>({
        method, url: url + path, data: payload, headers: writeHeaders(), params: context, signal,
      })).data
    } finally { pending.delete(key) }
  }
  async function all<T = Row>(path: string, params: Row = {}) {
    const result: T[] = []
    let cursor: string | undefined
    do {
      const page: List<T> = await get<List<T>>(path, { ...params, cursor })
      result.push(...page.items)
      if (!page.nextCursor || cursor === page.nextCursor) break
      cursor = page.nextCursor
    } while (cursor)
    return result
  }
  return {
    get, all,
    post: <T = Row>(path: string, data: unknown = {}) => save<T>('post', path, data),
    put: <T = Row>(path: string, data: unknown = {}) => save<T>('put', path, data),
  }
}
