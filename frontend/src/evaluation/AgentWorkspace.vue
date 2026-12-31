<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuth } from '../stores/auth'
import { dictionary, dictTypes, errorText, evaluationClient, selectedAgent, type Agent, type DictEntry } from './workspace'
import AgentDirectory from './AgentDirectory.vue'
import AgentRegistration from './AgentRegistration.vue'
import SelectedAgent from './SelectedAgent.vue'
import './evaluation.css'

const auth = useAuth(), route = useRoute(), router = useRouter()
const agents = ref<Agent[]>([])
const dictionaries = ref<Record<string, DictEntry[]>>({})
const selectedId = ref('')
const agent = computed(() => agents.value.find(a => a.id === selectedId.value && a.departmentId === auth.activeDepartment?.id))
const management = route.path === '/agent/agents'
const open = ref(false), loading = ref(true), error = ref(''), attempt = ref(0)
function storageKey(department: string) { return 'qa-diamond.agent.' + auth.user?.id + '.' + department }
function select(id: string) {
  if (!agents.value.some(a => a.id === id && a.departmentId === auth.activeDepartment?.id)) return
  selectedId.value = id
  try { sessionStorage.setItem(storageKey((auth.activeDepartment?.id || '')), id) } catch { /* tab storage may be disabled */ }
  if (Object.keys(route.query).length) void router.replace({ path: route.path })
}
function created(a: Agent) {
  open.value = false
  if (!auth.departments.some(d => d.id === a.departmentId)) return
  try { sessionStorage.setItem(storageKey(a.departmentId), a.id) } catch { /* selection is also kept in memory */ }
  if (a.departmentId !== (auth.activeDepartment?.id || '')) auth.selectDepartment(a.departmentId)
  else {
    agents.value = [a, ...agents.value.filter(item => item.id !== a.id)]
    select(a.id)
  }
  if (!management) void router.push('/agent/agents')
}
watch([() => auth.activeDepartment?.id, attempt], async ([departmentId], previous, onCleanup) => {
  open.value = false
  agents.value = []
  dictionaries.value = {}
  selectedId.value = ''
  error.value = ''
  loading.value = !!departmentId
  if (!departmentId) return
  if (previous[0] && previous[0] !== departmentId && Object.keys(route.query).length) void router.replace({ path: route.path })
  const request = new AbortController()
  onCleanup(() => request.abort())
  try {
    const [rows, entries] = await Promise.all([
      evaluationClient(departmentId, request.signal).all<Agent>('/agents'),
      Promise.all(dictTypes.map(async type => [type, await dictionary(type, request.signal)] as const)),
    ])
    if (request.signal.aborted) return
    agents.value = rows.filter(a => a.departmentId === departmentId)
    dictionaries.value = Object.fromEntries(entries)
    let preferred: string | null = null
    try { preferred = sessionStorage.getItem(storageKey(departmentId)) } catch { /* fallback to first visible agent */ }
    selectedId.value = selectedAgent(agents.value, departmentId, preferred)?.id || ''
  } catch (e) {
    if (!request.signal.aborted) error.value = errorText(e)
  } finally {
    if (!request.signal.aborted) loading.value = false
  }
}, { immediate: true, flush: 'sync' })
</script>

<template>
  <section class="ev-workspace">
    <header class="ev-heading">
      <div>
        <h1>{{ route.meta.title }}</h1>
        <p>{{ route.meta.description }}</p>
      </div>
      <div v-if="auth.activeDepartment && !loading && !error" class="ev-actions">
        <label v-if="agent && !management" class="agent-picker">
          <span>当前智能体</span>
          <select :value="agent.id" aria-label="切换智能体" @change="select(($event.target as HTMLSelectElement).value)">
            <option v-for="a in agents" :key="a.id" :value="a.id">{{ a.name }} · {{ a.agentKey }}</option>
          </select>
        </label>
        <button v-if="management && agent" class="ev-primary" @click="open = true">＋ 新增智能体</button>
      </div>
    </header>
    <p v-if="loading || !auth.activeDepartment && auth.departmentLoading" class="ev-empty" role="status">正在加载部门和智能体…</p>
    <section v-else-if="auth.departmentError || error" class="ev-error" role="alert">
      {{ auth.departmentError || error }}
      <button class="ev-link" @click="auth.departmentError ? auth.loadDepartments() : attempt++">重新加载</button>
    </section>
    <p v-else-if="!auth.activeDepartment" class="ev-empty">尚未获得部门权限，请联系系统管理员。</p>
    <section v-else-if="!agent" class="ev-panel ev-empty">
      <h2>{{ auth.activeDepartment.name }} 暂无智能体</h2>
      <p>先登记智能体，再配置环境、测试数据和评测用例。创建时可暂不填写版本号。</p>
      <button class="ev-primary" @click="open = true">＋ 新增智能体</button>
    </section>
    <div v-else :class="{ 'agent-columns': management }">
      <AgentDirectory v-if="management" :agents="agents" :selected="agent.id" @select="select" />
      <SelectedAgent :key="agent.departmentId + '/' + agent.id" :agent="agent" :dictionaries="dictionaries" />
    </div>
    <AgentRegistration v-if="open && auth.activeDepartment" @created="created" @close="open = false" />
  </section>
</template>

<style scoped>
.agent-columns { display: grid; grid-template-columns: minmax(254px, 26%) minmax(0, 1fr); gap: 18px; align-items: start }
@media(max-width: 1020px) { .agent-columns { grid-template-columns: minmax(0,1fr) } }
.agent-picker { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; color: var(--ev-muted) }
.agent-picker select { background: #f6f9ff; width: auto; margin: 0; border-radius: 18px; max-width: min(310px, 80vw); color: #1c4689; font-weight: 550 }
</style>
