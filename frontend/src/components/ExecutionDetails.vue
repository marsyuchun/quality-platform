<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { api, action, statusName, statusType, time, type Row } from '../api/client'
import { useAuth } from '../stores/auth'
import { ElMessageBox } from 'element-plus'
const props = defineProps<{ modelValue: boolean; job: Row | null; initialRunId?: string }>()
const emit = defineEmits(['update:modelValue', 'changed'])
const auth = useAuth(), history = ref<Row[]>([]), historyTotal = ref(0), historyPage = ref(1), status = ref(''), selected = ref(''), detail = ref<Row | null>(null), logs = ref<Row[]>([]), logTotal = ref(0), logPage = ref(1), projectPage = ref(1), loading = ref(false), retrying = ref(false)
const modeName = (value: string) => ({ SELECTED: '选择项目同步', FULL: '全量同步', INCREMENTAL: '增量同步' }[value] || '项目发现')
const triggerName = (value: string) => ({ SCHEDULED: '定时执行', RETRY: '失败重试', FIELD_BACKFILL: '字段补采' }[value] || '手动执行')
const snapshot = computed(() => detail.value?.configSnapshot)
const windowTime = (value: number | string) => new Date(value).toLocaleString('zh-CN', { hour12: false })
const snapshotUpdatedAfter = computed(() => {
  const config = snapshot.value
  if (!config || props.job?.kind !== 'REQUIREMENT') return
  if (config.syncMode === 'FULL' || detail.value?.triggerType === 'FIELD_BACKFILL' || config.updatedAfter === '') return '不限（全量同步）'
  if (config.updatedAfter === 'LAST_7_DAYS') {
    return config.resolvedUpdatedAfter == null ? '最近一周' : `最近一周（起点 ${windowTime(config.resolvedUpdatedAfter)}）`
  }
  if (config.updatedAfter) return windowTime(config.updatedAfter)
})
function requirementWindow(row: Row) {
  // 旧批次用 0 记录全量扫描，新批次用 null。
  const legacyFull = row.windowStart === 0 && row.strategy !== 'REMOTE_MODIFIED_WINDOW' && snapshot.value?.updatedAfter == null
  if (row.windowStart == null || legacyFull) {
    if (row.baseline) return row.watermarkBefore == null ? '首次全量同步' : '全量同步（重建基线）'
    return '全量同步'
  }
  return `同步窗口 ${windowTime(row.windowStart)} → ${time(row.windowEnd)}`
}
const stopping = ref(false)
async function stop() {
  if (!detail.value || stopping.value) return
  try { await ElMessageBox.confirm('停止本批次当前及后续任务？已同步的数据会保留，未完成项目不提交成功进度。', '停止执行', { confirmButtonText: '停止执行', cancelButtonText: '取消', type: 'warning' }) } catch { return }
  stopping.value = true
  await action(async () => { await api.post(`/runs/${detail.value!.id}/cancel`); await loadHistory(); await loadDetail(); emit('changed') }, '已提交停止请求')
  stopping.value = false
}
let polling = false
async function loadHistory() { if (!props.job) return; const data = (await api.get('/runs', { params: { jobId: props.job.id, page: historyPage.value, pageSize: 8, status: status.value } })).data; history.value = data.items; historyTotal.value = data.total }
async function loadDetail() {
  if (!selected.value) return
  const [run, log] = await Promise.all([api.get(`/runs/${selected.value}`, { params: { projectPage: projectPage.value, pageSize: 5 } }), api.get(`/runs/${selected.value}/logs`, { params: { page: logPage.value, pageSize: 20 } })])
  detail.value = run.data; logs.value = log.data.items; logTotal.value = log.data.total
}
async function choose(id: string) { selected.value = id; projectPage.value = 1; logPage.value = 1; loading.value = true; await action(loadDetail); loading.value = false }
async function reload() { await action(async () => { await loadHistory(); if (selected.value) await loadDetail() }) }
async function filter() { historyPage.value = 1; await action(loadHistory) }
async function retry() { if (!detail.value) return; retrying.value = true; await action(async () => { const accepted = (await api.post(`/runs/${detail.value!.id}/retry`)).data; status.value = ''; historyPage.value = 1; await loadHistory(); await choose(accepted.runIds[0]); emit('changed') }, props.job?.kind === 'REQUIREMENT' ? '已提交重试，失败项目将重新同步' : '已提交重试，失败项目将从原成功进度重新分页扫描'); retrying.value = false }
watch(() => props.modelValue, async open => { if (!open) { detail.value = null; selected.value = ''; return }; loading.value = true; status.value = ''; historyPage.value = 1; await action(async () => { await loadHistory(); const id = props.initialRunId || history.value[0]?.id; if (id) await choose(id) }); loading.value = false })
const timer = setInterval(async () => { if (!props.modelValue || polling) return; if (!history.value.some(row => ['RUNNING','QUEUED','CANCELLING'].includes(row.status)) && !['RUNNING','QUEUED','CANCELLING'].includes(detail.value?.status)) return; polling = true; try { await loadHistory(); await loadDetail() } catch { /* 保留当前内容，用户可手动刷新。 */ } finally { polling = false } }, 4000)
onUnmounted(() => clearInterval(timer))
</script>
<template><el-dialog :model-value="modelValue" @update:model-value="emit('update:modelValue', $event)" title="执行详情" width="1180px" class="execution-dialog" destroy-on-close><p class="dialog-subtitle">{{ job?.name }} · 每次执行独立留存配置、项目进度与日志</p>
  <div class="execution-layout"><aside class="run-history"><div class="history-heading"><h3>执行记录</h3><el-button link type="primary" @click="reload">刷新</el-button></div><el-select v-model="status" placeholder="全部结果" @change="filter"><el-option label="全部结果" value="" /><el-option v-for="value in ['SUCCESS','PARTIAL_FAILED','FAILED','RUNNING','CANCELLING','CANCELLED','SKIPPED','INTERRUPTED']" :key="value" :label="statusName(value)" :value="value" /></el-select>
    <button v-for="run in history" :key="run.id" :class="['history-item', { active: selected === run.id }]" @click="choose(run.id)"><span>{{ time(run.startedAt) }}</span><strong>{{ statusName(run.status) }}</strong><small>{{ triggerName(run.triggerType) }} · {{ run.id.slice(0,8) }}</small></button><el-empty v-if="!history.length" description="暂无执行记录" :image-size="50" /><el-pagination v-if="historyTotal > 8" v-model:current-page="historyPage" small :total="historyTotal" :page-size="8" layout="prev, next" @current-change="action(loadHistory)" /></aside>
    <section class="run-content" v-loading="loading"><template v-if="detail"><div class="run-summary-heading"><div><h3>执行 {{ detail.id.slice(0,8) }}</h3><p>{{ time(detail.startedAt) }} <span>→</span> {{ time(detail.endedAt) }}</p></div><el-tag :type="statusType(detail.status)">{{ statusName(detail.status) }}</el-tag></div><p class="run-message">{{ detail.message }}</p>
      <div class="run-metrics"><div v-for="metric in [{ key:'readCount',name:'读取' },{ key:'createdCount',name:'新增' },{ key:'updatedCount',name:'更新' },{ key:'unchangedCount',name:'未变化' },{ key:'failedCount',name:'失败' }]" :key="metric.key"><span>{{ metric.name }}</span><strong :class="{ 'danger-text': metric.key === 'failedCount' && detail[metric.key] > 0 }">{{ detail[metric.key] || 0 }}</strong></div></div>
      <div v-if="snapshot" class="snapshot"><h3>执行配置快照</h3><div><span>同步方式</span>{{ job?.kind === 'PROJECT' ? '项目发现' : modeName(snapshot.syncMode) }}<span>分页</span>{{ snapshot.pageSize }} 条 / 页</div>
        <div v-if="snapshotUpdatedAfter"><span>更新时间</span>{{ snapshotUpdatedAfter }}</div>
        <div><span>执行计划</span><code>{{ snapshot.cronExpression }}</code><span>时区</span>Asia/Shanghai</div><div><span>数据源</span>{{ snapshot.source?.edition === 'CENTRAL' ? '中心版' : 'Region 版' }} · 配置 v{{ snapshot.source?.version }}<span>扫描截止</span>{{ time(snapshot.cutoff) }}</div><p class="field-help">项目范围：{{ detail.scopeSnapshot?.map((p: Row) => p.name).join('、') || 'Token 可访问项目目录' }}</p></div>
      <div class="detail-section-heading"><h3>项目执行进度</h3><span class="muted">共 {{ detail.projects.total }} 项</span></div><el-table :data="detail.projects.items" size="small" class="run-project-table"><el-table-column label="项目 / 同步窗口" min-width="210"><template #default="{ row }"><strong>{{ row.projectName }}</strong>
        <div v-if="job?.kind === 'REQUIREMENT'" class="cell-caption">{{ requirementWindow(row) }}</div>
        <div v-else-if="row.windowStart !== null" class="cell-caption">{{ row.baseline ? '完整基线' : '同步窗口' }}：{{ time(row.windowStart) }} → {{ time(row.windowEnd) }}</div>
        <div class="cell-caption">{{ row.message }}</div></template></el-table-column><el-table-column label="分页 / 读取" width="120"><template #default="{ row }">{{ row.pageCount }} 页 · {{ row.readCount }} 条<div class="cell-caption">最近第 {{ row.lastPage }} 页</div></template></el-table-column><el-table-column label="任务 / 缺陷 / 关联" width="145"><template #default="{ row }">{{ row.taskCount }} / {{ row.bugCount }} / {{ row.relationCount }}</template></el-table-column><el-table-column label="结果 / 成功进度" min-width="155"><template #default="{ row }"><el-tag size="small" :type="statusType(row.status)">{{ statusName(row.status) }}</el-tag><div class="cell-caption">{{ time(row.watermarkAfter || row.watermarkBefore) }}</div></template></el-table-column></el-table><div class="pagination compact-pagination" v-if="detail.projects.total > 5"><el-pagination v-model:current-page="projectPage" small :total="detail.projects.total" :page-size="5" layout="prev, pager, next" @current-change="action(loadDetail)" /></div>
      <div class="detail-section-heading"><h3>执行日志</h3><span class="muted">{{ logTotal }} 条</span></div><div class="run-logs"><div v-for="log in logs" :key="log.id" :class="{ 'log-error': log.levelCode === 'ERROR' }"><time>{{ time(log.loggedAt) }}</time><span>{{ log.levelCode }}</span><p>{{ log.message }}</p></div><p v-if="!logs.length" class="muted">暂无日志</p></div><div class="pagination compact-pagination" v-if="logTotal > 20"><el-pagination v-model:current-page="logPage" small :total="logTotal" :page-size="20" layout="prev, pager, next" @current-change="action(loadDetail)" /></div>
    </template><el-empty v-else description="选择一条执行记录查看详情" /></section>
  </div><template #footer><el-button v-if="auth.user?.adminFlag && ['QUEUED','RUNNING','CANCELLING'].includes(detail?.status)" type="danger" :disabled="detail?.status === 'CANCELLING'" :loading="stopping" @click="stop">{{ detail?.status === 'CANCELLING' ? '停止中' : '停止执行' }}</el-button><el-button v-if="auth.user?.adminFlag && ['FAILED','PARTIAL_FAILED','INTERRUPTED'].includes(detail?.status)" type="primary" :loading="retrying" @click="retry">重试失败项目</el-button><el-button @click="emit('update:modelValue', false)">关闭</el-button></template>
</el-dialog></template>
