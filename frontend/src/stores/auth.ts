import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { isAxiosError } from 'axios'
import { api, query, refreshCsrf, clearCsrf, explain, type Row } from '../api/client.ts'

export type Department = { id: string; name: string; parentId: string | null }
export type DepartmentNode = Department & { children: DepartmentNode[]; depth: number; path: string }

// The API returns only granted departments. Do not add or infer grants for missing ancestors.
export function buildDepartmentTree(items: Department[]): DepartmentNode[] {
  const nodes = new Map<string, DepartmentNode>()
  for (const item of items) nodes.set(item.id, { ...item, children: [], depth: 0, path: item.name })
  const roots: DepartmentNode[] = []
  for (const node of nodes.values()) {
    const parent = node.parentId && nodes.get(node.parentId)
    if (parent) parent.children.push(node)
    else roots.push(node)
  }
  const queue = [...roots]
  for (const node of queue) {
    for (const child of node.children) {
      child.depth = node.depth + 1
      child.path = node.path + ' / ' + child.name
      queue.push(child)
    }
  }
  return roots
}

export const useAuth = defineStore('auth', () => {
  const user = ref<Row | null>(null)
  const initialized = ref(false)
  const departments = ref<Department[]>([])
  const departmentTree = computed(() => buildDepartmentTree(departments.value))
  const departmentError = ref('')
  const departmentLoading = ref(false)
  // A successful empty list grants access to public items only.
  const departmentsReady = ref(false)
  const activeDepartmentId = ref('')
  const activeDepartment = computed(() => departments.value.find(item => item.id === activeDepartmentId.value))
  let departmentRequest: AbortController | undefined

  function resetDepartments() {
    departmentRequest?.abort()
    departmentsReady.value = false
    departments.value = []
    departmentLoading.value = false
    departmentError.value = ''
    activeDepartmentId.value = ''
  }

  async function loadDepartments() {
    if (!user.value || user.value.mustChangePassword) return
    departmentRequest?.abort()
    const request = new AbortController()
    departmentRequest = request
    departmentsReady.value = false
    departmentLoading.value = true
    departmentError.value = ''
    try {
      const { data } = await query<Department[]>('/departments', {}, { signal: request.signal })
      if (request.signal.aborted) return
      if (!Array.isArray(data) || data.some(item => !item?.id || !item.name || !('parentId' in item))) {
        departmentError.value = '部门数据格式不兼容，请检查 Python 后端和部门表是否已升级。'
        departments.value = []
        return
      }
      if (user.value.adminFlag && !data.some(item => item.parentId === null)) {
        departmentError.value = '未找到总部，请检查部门表是否已升级并初始化。'
        departments.value = []
        return
      }
      departments.value = data
      let preferred = activeDepartmentId.value
      if (!preferred && data.length > 1) {
        try { preferred = localStorage.getItem('qa-diamond.department.' + user.value.id) || '' } catch {}
      }
      activeDepartmentId.value = data.find(item => item.id === preferred)?.id || data[0]?.id || ''
      departmentsReady.value = true
    } catch (cause) {
      if (request.signal.aborted) return
      departmentError.value = isAxiosError(cause) && cause.response?.status === 404
        ? '当前服务未提供部门接口，请切换至 Python 后端。'
        : '部门列表加载失败，' + explain(cause)
      departments.value = []
    } finally {
      if (!request.signal.aborted) departmentLoading.value = false
    }
  }

  function selectDepartment(id: string) {
    if (!user.value || departments.value.length < 2 || !departments.value.some(item => item.id === id)) return
    activeDepartmentId.value = id
    try { localStorage.setItem('qa-diamond.department.' + user.value.id, id) } catch {}
  }

  async function load() {
    resetDepartments()
    initialized.value = false
    try {
      const { data } = await api.get('/auth/me', { params: { summary: true } })
      if (typeof data?.id !== 'string' || !data.id) return
      user.value = data
    } catch (cause) {
      if (!isAxiosError(cause) || cause.response?.status !== 401) return
      user.value = null
    }
    initialized.value = true
  }
  async function login(username: string, password: string) {
    resetDepartments()
    const { data } = await api.post('/auth/login', { username, password })
    clearCsrf()
    user.value = data
    initialized.value = true
    await refreshCsrf()
  }
  async function logout() {
    await api.post('/auth/logout')
    clear()
    await refreshCsrf()
  }
  function clear() {
    resetDepartments()
    user.value = null
    initialized.value = true
    clearCsrf()
  }
  return {
    user, initialized, load, login, logout, clear,
    departments, departmentTree, activeDepartment, departmentError, departmentLoading, departmentsReady,
    loadDepartments, selectDepartment,
  }
})
