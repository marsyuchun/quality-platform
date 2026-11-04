<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import PageHeading from '../components/PageHeading.vue'
import JobConfiguration from '../components/JobConfiguration.vue'
import ExecutionDetails from '../components/ExecutionDetails.vue'
import { api, action, time, statusName, statusType, type Row } from '../api/client'
import { useAuth } from '../stores/auth'
import { ElMessageBox } from 'element-plus'
const auth = useAuth(), router = useRouter(), jobs = ref<Row[]>([]), source = ref<Row>({}), projects = ref<Row[]>([]), projectTotal = ref(0), loading = ref(false), busy = ref(''), configurationOpen = ref(false), detailsOpen = ref(false), selectedJob = ref<Row | null>(null), initialRun = ref('')
const recent = computed(() => jobs.value.filter(job => job.latestRun).sort((a,b) => b.latestRun.startedAt - a.latestRun.startedAt))
const modeName = (job: Row) => job.kind === 'PROJECT' ? '项目发现' : ({ SELECTED: '选择项目同步', FULL: '全量同步', INCREMENTAL: '增量同步' }[job.syncMode as string] || job.syncMode)
async function load() { await action(async () => { jobs.value = (await api.get('/jobs')).data; if (auth.user?.adminFlag) source.value = (await api.get('/source')).data; const data = (await api.get('/projects', { params: { pageSize: 1 } })).data; projectTotal.value = data.total }) }
async function loadProjects() { const all: Row[] = []; let page = 1; while (true) { const data = (await api.get('/projects', { params: { onboarded: true, page: page++, pageSize: 200 } })).data; all.push(...data.items.filter((p: Row) => p.available)); if ((page - 1) * 200 >= data.total) break } projects.value = all }
async function configure(job: Row) { await action(loadProjects); selectedJob.value = job; configurationOpen.value = true }
function detail(job: Row, runId = '') { selectedJob.value = job; initialRun.value = runId || job.activeRun?.id || ''; detailsOpen.value = true }
async function run(job: Row) { busy.value = job.id; await action(async () => { const result = (await api.post(`/jobs/${job.id}/run`)).data; await load(); detail(job, result.runIds[0]) }, '任务已提交'); busy.value = '' }
async function stop(job: Row) {
  try { await ElMessageBox.confirm('停止本批次当前及后续任务？已同步的数据会保留。', '停止执行', { confirmButtonText: '停止执行', cancelButtonText: '取消', type: 'warning' }) } catch { return }
  busy.value = job.id
  await action(async () => { await api.post(`/runs/${job.activeRun.id}/cancel`); await load() }, '已提交停止请求')
  busy.value = ''
}
async function scan() { busy.value = 'scan'; await action(async () => { const result = (await api.post('/jobs/scan')).data; await load(); const first = jobs.value.find(job => job.enabled); if (first) detail(first, result.runIds[0]) }, '已提交扫描，将按项目发现、需求、关联顺序执行'); busy.value = '' }
let refreshing = false, refreshedAt = Date.now()
const timer = setInterval(async () => {
  if (refreshing) return
  const active = jobs.value.some(job => ['RUNNING','QUEUED','CANCELLING'].includes(job.activeRun?.status))
  if (!active && Date.now() - refreshedAt < 30000) return
  refreshing = true; refreshedAt = Date.now()
  try { await load() } finally { refreshing = false }
}, 5000)
onUnmounted(() => clearInterval(timer))
onMounted(async () => { loading.value = true; await load(); loading.value = false })
</script>
<template><PageHeading title="云效任务" section="定时任务" description="按接入项目扫描变更，需求同步支持三种方式"><template v-if="auth.user?.adminFlag"><el-button :loading="busy === 'scan'" :disabled="jobs.some(job => job.activeRun)" @click="scan">执行一次扫描</el-button><el-button type="primary" :loading="busy === 'discover'" :disabled="!!jobs[0]?.activeRun" @click="jobs[0] && run(jobs[0])">通过 Token 获取项目</el-button></template></PageHeading>
  <div class="source-summary"><strong>阿里云效</strong><el-tag v-if="auth.user?.adminFlag" :type="source.verified ? 'success' : 'info'">{{ source.verified ? '连接已验证' : source.configured ? '已配置 · 待验证' : '尚未配置' }}</el-tag><span>已获取 {{ projectTotal }} 个项目</span><el-button @click="router.push('/system/projects')">项目管理</el-button><el-button v-if="auth.user?.adminFlag && !source.configured" link type="primary" @click="router.push('/system/configuration')">前往配置令牌 →</el-button></div>
  <div class="notice compact">默认每小时定点扫描；相同计划按项目发现 → 需求同步 → 关联任务与缺陷顺序执行。</div>
  <section class="table-panel"><div class="panel-title"><h2>云效任务列表</h2><span class="muted">{{ jobs.length }} 项任务 · Asia/Shanghai</span></div><el-table :data="jobs" v-loading="loading" class="jobs-table"><el-table-column label="任务" min-width="185"><template #default="{ row }"><strong>{{ row.name }}</strong><div v-if="row.activeRun" class="cell-caption">当前：{{ statusName(row.activeRun.status) }}</div><div v-else-if="row.latestRun" class="cell-caption">上次：{{ statusName(row.latestRun.status) }}</div></template></el-table-column><el-table-column label="方式 / 项目范围" min-width="170"><template #default="{ row }">{{ modeName(row) }}<div class="cell-caption">{{ row.kind === 'PROJECT' ? 'Token 可访问项目' : row.syncMode === 'SELECTED' ? (auth.user?.adminFlag ? `${row.selectedProjects?.length || 0} 个指定接入项目` : '指定接入项目') : '全部接入项目' }}</div></template></el-table-column><el-table-column label="Cron / 下次执行" min-width="185"><template #default="{ row }"><code>{{ row.cronExpression }}</code><div class="cell-caption">{{ row.enabled ? time(row.nextTimes?.[0]) : '调度已暂停' }}</div></template></el-table-column><el-table-column label="调度" width="110"><template #default="{ row }"><el-tag :type="row.enabled ? 'success' : 'info'">{{ row.enabled ? '已启用' : '已暂停' }}</el-tag></template></el-table-column><el-table-column label="操作" class-name="job-actions" :min-width="auth.user?.adminFlag ? 270 : 110"><template #default="{ row }"><template v-if="auth.user?.adminFlag"><el-button v-if="['QUEUED','RUNNING','CANCELLING'].includes(row.activeRun?.status)" size="small" type="danger" plain :loading="busy === row.id" :disabled="row.activeRun?.status === 'CANCELLING'" @click="stop(row)">{{ row.activeRun?.status === 'CANCELLING' ? '停止中' : '停止执行' }}</el-button><el-button v-else size="small" :loading="busy === row.id" @click="run(row)">立即执行</el-button></template><el-button v-if="auth.user?.adminFlag" size="small" @click="configure(row)">配置任务</el-button><el-button size="small" @click="detail(row)">执行详情</el-button></template></el-table-column></el-table></section>
  <section v-if="auth.user?.adminFlag" class="table-panel recent-runs"><div class="panel-title"><h2>最近执行</h2><span class="muted">每次运行独立留存记录</span></div><el-table :data="recent" empty-text="暂无执行记录，请先配置令牌并获取项目"><el-table-column label="执行批次 / 任务" min-width="260"><template #default="{ row }"><code>{{ row.latestRun.id.slice(0,8) }}</code><span class="cell-dot">·</span>{{ row.name }}</template></el-table-column><el-table-column label="开始时间" min-width="180"><template #default="{ row }">{{ time(row.latestRun.startedAt) }}</template></el-table-column><el-table-column label="结果" width="130"><template #default="{ row }"><el-tag :type="statusType(row.latestRun.status)">{{ statusName(row.latestRun.status) }}</el-tag></template></el-table-column><el-table-column label="操作" width="120"><template #default="{ row }"><el-button size="small" @click="detail(row, row.latestRun.id)">执行详情</el-button></template></el-table-column></el-table></section>
  <p class="page-footnote">新项目默认不接入；定时任务只处理当前接入范围，所有内容均为读取云效后的本地同步结果。</p>
  <JobConfiguration v-model="configurationOpen" :job="selectedJob" :projects="projects" @saved="load" /><ExecutionDetails v-model="detailsOpen" :job="selectedJob" :initial-run-id="initialRun" @changed="load" />
</template>
