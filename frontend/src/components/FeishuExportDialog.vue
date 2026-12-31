<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { api, query, explain, isNotFound } from '../api/client'

type Target = { name: string; documentToken: string; tableId: string }
type ExportJob = {
  id: string; status: 'QUEUED' | 'RUNNING' | 'SUCCESS' | 'FAILED'
  total: number; processed: number; created: number; updated: number; addedFields: string[]; error: string
  documentToken: string; tableId: string; targetName: string; projectId?: string
}
const props = defineProps<{ projectId: string; projectName: string }>()
const emit = defineEmits<{ close: []; unavailable: [projectId: string] }>()
const path = '/requirements/feishu'
const controller = new AbortController()
const { signal } = controller
let pollTimer: ReturnType<typeof setTimeout> | undefined
let lastStatusPath = 'latest'

const targets = ref<Target[]>([])
const revision = ref<number>()
const targetKey = (target: Target) => JSON.stringify([target.documentToken, target.tableId])
const selection = ref(''), selectedProject = ref<string | undefined>(props.projectId || undefined), previousProject = ref('')
const unavailableProject = ref('')
const target = computed(() => targets.value.find(item => targetKey(item) === selection.value))
const job = ref<ExportJob | null>(null)
const loading = ref(true), submitting = ref(false), readingStatus = ref(false)
const loadError = ref(''), statusError = ref(''), submitError = ref('')
const running = computed(() => job.value?.status === 'QUEUED' || job.value?.status === 'RUNNING')
const ready = computed(() => !loading.value && !loadError.value && !statusError.value && !readingStatus.value
  && !submitting.value && !running.value && !!target.value && selectedProject.value !== undefined)
const partial = computed(() => job.value?.status === 'FAILED' && (job.value.created > 0 || job.value.updated > 0 || job.value.addedFields.length > 0))
const previousTarget = computed(() => targets.value.find(item => item.documentToken === job.value?.documentToken && item.tableId === job.value?.tableId))
const projectLabel = (id?: string) => !id ? '全部业务可见项目（跨部门）' : id === props.projectId ? props.projectName : id
const statusLabel = computed(() => {
  if (!job.value) return ''
  if (partial.value) return '部分写入'
  return { QUEUED: '排队中', RUNNING: '写入中', SUCCESS: '写入完成', FAILED: '写入失败' }[job.value.status]
})

function waitForProgress() {
  clearTimeout(pollTimer)
  if (running.value && !signal.aborted) pollTimer = setTimeout(() => readStatus(), 1500)
}

async function readStatus(task = job.value?.id || 'latest') {
  if (readingStatus.value) return
  clearTimeout(pollTimer)
  readingStatus.value = true
  try {
    lastStatusPath = task
    const { data } = await query<ExportJob | null>(path + '/exports/' + encodeURIComponent(task), {}, { signal })
    if (signal.aborted) return
    job.value = data || null
    statusError.value = ''
    waitForProgress()
  } catch (error) {
    if (!signal.aborted) statusError.value = explain(error)
  } finally {
    if (!signal.aborted) readingStatus.value = false
  }
}

async function initialize() {
  if (submitting.value) return
  loading.value = true
  loadError.value = submitError.value = ''
  try {
    const [{ data }] = await Promise.all([
      query<{ items: Target[]; revision: number }>(path + '/targets', {}, { signal }), readStatus('latest'),
    ])
    if (signal.aborted) return
    targets.value = data.items
    revision.value = data.revision
    if (!target.value) selection.value = data.items.length === 1 ? targetKey(data.items[0]) : ''
  } catch (error) {
    if (!signal.aborted) loadError.value = explain(error)
  } finally {
    if (!signal.aborted) loading.value = false
  }
}

function useFailedScope() {
  if (!job.value || !previousTarget.value) return
  selection.value = targetKey(previousTarget.value)
  selectedProject.value = job.value.projectId || ''
  previousProject.value = selectedProject.value
}

async function start() {
  if (!ready.value || !target.value || revision.value === undefined) return
  submitting.value = true
  submitError.value = ''
  const payload = { documentToken: target.value.documentToken, tableId: target.value.tableId, revision: revision.value,
    ...(selectedProject.value ? { projectId: selectedProject.value } : {}) }
  try {
    const { data } = await api.post<ExportJob>(path + '/exports', payload, { signal })
    if (!signal.aborted) { job.value = data; waitForProgress() }
  } catch (error) {
    if (!signal.aborted) {
      if (payload.projectId && isNotFound(error)) {
        unavailableProject.value = payload.projectId
        previousProject.value = ''
        selectedProject.value = undefined
        submitError.value = '原项目不可用，请重新选择写入范围'
        emit('unavailable', payload.projectId)
        return
      }
      submitError.value = explain(error)
      await readStatus('latest')
    }
  } finally {
    if (!signal.aborted) submitting.value = false
  }
}

onMounted(initialize)
onUnmounted(() => { controller.abort(); clearTimeout(pollTimer) })
</script>

<template>
  <el-dialog :model-value="true" title="写入飞书" width="min(580px, 94vw)" :show-close="!submitting"
    :close-on-click-modal="false" :close-on-press-escape="!submitting" @close="emit('close')">
    <p v-if="loading" role="status">正在读取目标表和最近任务…</p>
    <div v-if="loadError || submitError" class="error-row" role="alert">
      <span>{{ loadError || submitError }}</span><el-button size="small" :disabled="loading" @click="initialize">刷新配置和任务</el-button>
    </div>
    <template v-if="!loading && !loadError">
      <el-form label-position="top" :disabled="submitting || running">
        <el-form-item label="目标数据表" for="export-feishu-target">
          <el-select id="export-feishu-target" v-model="selection" filterable placeholder="选择多维表格及目标数据表" :disabled="!targets.length">
            <el-option v-for="item in targets" :key="targetKey(item)" :value="targetKey(item)" :label="item.name + ' · ' + item.tableId" />
          </el-select>
          <p v-if="!targets.length" class="hint">请在飞书连接器中配置多维表格及其默认数据表标识。</p>
        </el-form-item>
        <el-form-item label="写入范围">
          <el-radio-group v-model="selectedProject" aria-label="写入范围">
            <el-radio-button value="">全部业务可见项目（跨部门）</el-radio-button>
            <el-radio-button v-if="projectId" :value="projectId">仅当前项目 · {{ projectName }}</el-radio-button>
            <el-radio-button v-if="previousProject && previousProject !== projectId" :value="previousProject">上次项目 · {{ previousProject }}</el-radio-button>
          </el-radio-group>
        </el-form-item>
      </el-form>
      <p class="hint">请确认写入范围。所选项目的全部需求均会写入，不受当前部门、列表筛选和分页限制。系统按字段名称或别名自动匹配，补建缺少的列，并按平台需求 ID 新增或更新记录。</p>
    </template>
    <section v-if="job" class="job" aria-label="最近写入任务">
      <h3>最近任务 <el-tag :type="job.status === 'FAILED' ? 'danger' : job.status === 'SUCCESS' ? 'success' : 'info'">{{ statusLabel }}</el-tag></h3>
      <p>{{ job.targetName || '目标数据表' }} · {{ job.tableId }} · {{ projectLabel(job.projectId) }}</p>
      <p aria-live="polite">已处理 {{ job.processed }} / {{ job.total }} 条，新增 {{ job.created }} 条，更新 {{ job.updated }} 条。</p>
      <p v-if="job.addedFields.length">已建列：{{ job.addedFields.join('、') }}</p>
      <p v-if="job.error" class="error-text" role="alert">{{ job.error }}</p>
      <p v-if="job.projectId && job.projectId === unavailableProject" class="hint">上次项目不可用，无法沿用原范围。</p>
      <template v-else-if="job.status === 'FAILED' && !loading && !loadError">
        <p class="hint">{{ previousTarget ? '可重新使用上次目标表和范围，再点击「确认写入」。' : '原目标表已移出连接器配置。请先恢复配置，或选择其他目标表。' }}</p>
        <el-button v-if="previousTarget" size="small" :disabled="submitting" @click="useFailedScope">使用上次目标和范围</el-button>
      </template>
      <p v-if="running" class="hint">关闭弹窗后任务继续运行，再次打开可查看进度。</p>
    </section>
    <div v-if="statusError" class="error-row" role="alert">
      <span>任务状态读取失败，{{ statusError }}</span><el-button size="small" :loading="readingStatus" @click="readStatus(lastStatusPath)">重查状态</el-button>
    </div>
    <template #footer>
      <el-button :disabled="submitting" @click="emit('close')">关闭</el-button>
      <el-button type="primary" :disabled="!ready" :loading="submitting" @click="start">确认写入</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.hint { margin: 6px 0; color: var(--el-text-color-secondary); font-size: 13px; line-height: 1.6; }
.job { margin-top: 20px; padding-top: 14px; border-top: 1px solid var(--el-border-color-lighter); overflow-wrap: anywhere; }
.job h3 { display: flex; align-items: center; gap: 10px; margin: 0; }
.job p { margin: 8px 0; }
.error-row { display: flex; align-items: center; gap: 10px; margin-bottom: 10px; }
.error-row, .error-text { color: var(--el-color-danger); }
</style>
