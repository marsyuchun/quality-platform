<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { useRoute } from 'vue-router'
import { isAxiosError } from 'axios'
import { query } from '../api/client'
import { useAuth } from '../stores/auth'
import { message } from '../automation/useAutomation'
import type { BusinessLine, Catalog, Report, Scope } from '../automation/model'
import AutomationBusinessLineForm from '../components/AutomationBusinessLineForm.vue'
import AutomationCases from '../components/AutomationCases.vue'
import AutomationServices from '../components/AutomationServices.vue'
import AutomationScenes from '../components/AutomationScenes.vue'
import AutomationReportsView from './AutomationReportsView.vue'
import AutomationEnvironmentDialog from '../components/AutomationEnvironmentDialog.vue'
import AutomationRunDialog from '../components/AutomationRunDialog.vue'
import AutomationReportDialog from '../components/AutomationReportDialog.vue'

const route = useRoute()
const auth = useAuth()
const departmentId = computed(() => auth.activeDepartment?.id || '')
const area = computed(() => route.path.split('/').pop())
const records = computed(() => area.value === 'api')
const lines = shallowRef<BusinessLine[]>([])
const lineId = ref('')
const scope = computed<Scope>(() => ({ departmentId: departmentId.value, businessLineId: lineId.value }))
const current = computed(() => lines.value.find(line => line.id === lineId.value))
const catalog = shallowRef<Catalog>()
const editingLine = ref<'new' | 'edit'>()
const saving = ref(false)
const loading = ref(false)
const error = ref('')
const configuring = ref(false)
const run = ref<{ sceneId?: string }>()
const detail = shallowRef<Report>()
const editing = ref<{ id?: string }>()
const reload = ref(0)
const storageKey = () => 'qa-diamond.automation.line.' + auth.user?.id + '.' + departmentId.value
let request: AbortController | undefined
onBeforeUnmount(() => request?.abort())

function reset() {
  catalog.value = undefined
  editingLine.value = run.value = editing.value = detail.value = undefined
  configuring.value = false
}
async function refresh(id = lineId.value) {
  request?.abort()
  const controller = request = new AbortController()
  const { signal } = controller
  loading.value = true
  error.value = ''
  const department = departmentId.value
  const readCatalog = (businessLineId?: string) => query<Catalog>('/automation/catalog', { departmentId: department, businessLineId }, { signal })
  try {
    if (!department) return
    if (!id) {
      const { data } = await readCatalog()
      if (signal.aborted) return
      lines.value = data.businessLines.filter(line => line.departmentId === department)
      let last = ''
      try { last = sessionStorage.getItem(storageKey()) || '' } catch {}
      id = lines.value.find(line => line.id === last)?.id || lines.value[0]?.id || ''
      if (!id) return
    }
    const { data } = await readCatalog(id)
    if (signal.aborted) return
    lines.value = data.businessLines.filter(line => line.departmentId === department)
    if (!lines.value.some(line => line.id === id)) throw new Error('当前业务线不可用，请刷新目录')
    lineId.value = id
    catalog.value = { businessLines: lines.value, environments: data.environments.filter(e =>
      e.businessLineId === id && e.departmentId === department) }
    try { sessionStorage.setItem(storageKey(), id) } catch {}
  } catch (cause) {
    if (signal.aborted) return
    if (isAxiosError(cause) && [401, 403, 404, 503].includes(cause.response?.status || 0)) {
      reset()
      lines.value = []
    }
    error.value = message(cause)
    if (!catalog.value) lineId.value = ''
  } finally {
    if (!signal.aborted) loading.value = false
  }
}
function switchLine(id: string) {
  if (run.value || saving.value) return
  if (id !== lineId.value) reset()
  lineId.value = id
  void refresh(id)
}
watch([departmentId, () => auth.user?.id], () => {
  reset()
  lines.value = []
  lineId.value = ''
  void refresh()
}, { immediate: true, flush: 'sync' })
function lineSaved(line: BusinessLine) {
  if (line.departmentId !== departmentId.value) return
  editingLine.value = undefined
  saving.value = false
  switchLine(line.id)
}
function showReport(report: Report) {
  run.value = undefined
  detail.value = report
  reload.value++
}
</script>

<template>
  <section class="automation-workspace">
    <div class="page-heading">
      <div>
        <div class="auto-title">
          <h1>{{ records ? '执行记录' : route.meta.title }}</h1>
          <label v-if="lines.length">业务线
            <el-select :model-value="lineId" aria-label="当前业务线" :disabled="loading || !!run" @change="switchLine">
              <el-option v-for="line in lines" :key="line.id" :label="line.name" :value="line.id" />
            </el-select>
          </label>
          <el-button v-if="current" link @click="editingLine = 'edit'">管理业务线</el-button>
        </div>
        <p>{{ route.meta.description }}</p>
      </div>
      <div v-if="catalog && (records || area === 'scenes')" class="heading-actions">
        <el-button @click="configuring = true">配置环境</el-button>
        <el-button v-if="records" type="primary" @click="run = {}">执行场景</el-button>
        <el-button v-else type="primary" @click="editing = {}">＋ 新增场景</el-button>
      </div>
    </div>
    <el-alert v-if="error" type="error" :closable="false" :title="error">
      <el-button link @click="refresh()">重新加载</el-button>
    </el-alert>
    <template v-if="catalog && current">
      <div :key="departmentId + '/' + lineId">
        <AutomationCases v-if="area === 'cases'" :scope="scope" :catalog="catalog" @refresh="refresh()" />
        <AutomationServices v-else-if="area === 'services'" :scope="scope" :catalog="catalog" @refresh="refresh()" />
        <AutomationScenes v-else-if="area === 'scenes'" :scope="scope" v-model:editing="editing"
          @run="id => run = { sceneId: id }" />
        <AutomationReportsView v-else :scope="scope" :completed-only="!records" :reload="reload"
          @detail="detail = $event" />
        <AutomationEnvironmentDialog v-if="configuring" :scope="scope" :catalog="catalog"
          @refresh="refresh()" @close="configuring = false" />
        <AutomationRunDialog v-if="run" :scope="scope" :initial-id="run.sceneId"
          @close="run = undefined; reload++" @completed="showReport" />
        <AutomationReportDialog v-if="detail" :report="detail" @close="detail = undefined" />
      </div>
    </template>
    <p v-else-if="auth.departmentLoading || loading" class="muted">正在加载业务线和环境…</p>
    <el-empty v-else-if="!error" :description="!departmentId ? '请联系管理员分配部门权限' : '当前部门还没有业务线'">
      <el-button v-if="departmentId" type="primary" @click="editingLine = 'new'">新增业务线</el-button>
    </el-empty>
    <el-dialog v-if="editingLine" :model-value="true" title="管理业务线" width="min(500px, 94vw)"
      :close-on-click-modal="false" :show-close="!saving" :close-on-press-escape="!saving" @close="editingLine = undefined">
      <p class="muted">{{ auth.activeDepartment?.name }}</p>
      <div class="line-actions">
        <el-button v-if="current" :disabled="saving" :type="editingLine === 'edit' ? 'primary' : 'default'" @click="editingLine = 'edit'">重命名</el-button>
        <el-button :disabled="saving" :type="editingLine === 'new' ? 'primary' : 'default'" @click="editingLine = 'new'">新增业务线</el-button>
      </div>
      <AutomationBusinessLineForm :key="editingLine" :current="editingLine === 'edit' ? current : undefined"
        :department-id="departmentId" cancellable v-model:saving="saving" @saved="lineSaved" @cancel="editingLine = undefined" />
    </el-dialog>
  </section>
</template>

<style scoped>
.page-heading, .auto-title { flex-wrap:wrap }
.auto-title, .auto-title label { display:flex; align-items:center; gap:12px }
.auto-title h1 { margin:0 }
.auto-title label { font-size:13px; color:#59708e; gap:7px }
.auto-title .el-select { width:clamp(120px,11vw,186px) }
.auto-title + p { margin-top:6px }
.line-actions { margin:12px 0 }
.automation-workspace :deep(.automation-actions) { display:flex; justify-content:flex-end; flex-wrap:wrap; gap:10px; margin-bottom:14px }
.automation-workspace :deep(.el-alert) { margin-bottom:14px }
.automation-workspace :deep(.el-dialog) { max-width:95vw }
</style>
