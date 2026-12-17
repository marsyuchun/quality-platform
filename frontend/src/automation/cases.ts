import { computed, onScopeDispose, ref, shallowRef } from 'vue'
import { ElMessageBox } from 'element-plus'
import { api } from '../api/client'
import { useAuth } from '../stores/auth'
import type { CaseDetail, CaseRow, Catalog, Page, Scope, Service, Stage } from './model'
import { validateCases, type ApiCase } from './runner'
import { message } from './useAutomation'

export const stageTitles: Record<Stage, string> = {
  DRAFT: '草稿', IN_REVIEW: '待评审', REJECTED: '已驳回', APPROVED: '待发布', PUBLISHED: '生效中',
}
export type CaseAction = 'submit' | 'review' | 'publish'
export type Decision = 'APPROVE' | 'REJECT'

const services = '/automation/services'
const cases = '/automation/cases'

export function useServiceOptions(scope: Scope) {
  const items = shallowRef<Service[]>([])
  const loading = ref(false)
  const error = ref('')
  let request: AbortController | undefined
  onScopeDispose(() => request?.abort())

  // Service selectors must also include services beyond the first API page.
  async function load() {
    request?.abort()
    request = new AbortController()
    const signal = request.signal
    loading.value = true
    error.value = ''
    const found: Service[] = []
    try {
      for (let page = 1; !signal.aborted; page++) {
        const { data } = await api.get<Page<Service>>(services, { params: { ...scope, page, pageSize: 200 }, signal })
        found.push(...data.items)
        if (found.length >= data.total || !data.items.length) break
      }
      if (!signal.aborted) items.value = found
    } catch (cause) {
      if (!signal.aborted) error.value = message(cause)
    } finally {
      if (!signal.aborted) loading.value = false
    }
  }
  return { items, loading, error, load }
}

export function useScopeLabel(props: {scope: Scope; catalog: Catalog}) {
  const auth = useAuth()
  const department = computed(() => auth.departments.find(item => item.id === props.scope.departmentId)?.name)
  const line = computed(() => props.catalog.businessLines.find(item => item.id === props.scope.businessLineId)?.name)
  return computed(() => [department.value, line.value].filter(Boolean).join(' / '))
}

export async function confirmDiscard(dirty: boolean) {
  if (!dirty) return true
  try {
    await ElMessageBox.confirm('尚有未保存的修改，确认放弃吗？', '放弃修改', {
      type: 'warning', confirmButtonText: '确认放弃', cancelButtonText: '继续编辑',
    })
    return true
  } catch { return false }
}

export async function saveService(scope: Scope, input: string, current?: Service) {
  const name = input.trim()
  if (!name || name.length > 60) throw new Error('服务名称应为 1 至 60 个字符')
  if (current) return (await api.put<Service>(services + '/' + current.id, { name, revision: current.revision }, { params: scope })).data
  return (await api.post<Service>(services, { name }, { params: scope })).data
}

export async function getCase(scope: Scope, id: string, signal: AbortSignal) {
  return (await api.get<CaseDetail>(cases + '/' + id, { params: scope, signal })).data
}

export async function saveDraft(scope: Scope, serviceId: string, item: ApiCase, row?: CaseRow) {
  if (!serviceId) throw new Error('请选择平台服务')
  validateCases([item])
  const { name, ...template } = item
  const pending = row?.pendingVersion
  const path = row ? cases + '/' + row.id + '/versions' : cases
  // Keep user-defined parameter keys out of Axios's configuration merging.
  await api.request({
    url: pending ? path + '/' + pending.versionNo : path, method: pending ? 'PUT' : 'POST', params: scope,
    headers: { 'Content-Type': 'application/json' },
    data: JSON.stringify({ serviceId, template, ...(row ? { revision: row.revision } : { name }) }),
  })
}

export async function changeVersion(scope: Scope, row: CaseDetail, action: CaseAction, decision?: Decision, comment = '') {
  const version = row.pendingVersion
  if (!version) throw new Error('没有进行中的版本，请刷新列表')
  if (decision === 'REJECT' && !comment.trim()) throw new Error('请填写驳回原因')
  const path = cases + '/' + row.id + '/versions/' + version.versionNo + '/' + action
  await api.post(path, { revision: row.revision, ...(action === 'review' ? { decision, comment: comment.trim() } : {}) },
    { params: scope })
}
