<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { useRoute } from 'vue-router'
import PageHeading from '../components/PageHeading.vue'
import FeishuExportDialog from '../components/FeishuExportDialog.vue'
import { useAuth } from '../stores/auth'
import RequirementColumnSettings from '../components/RequirementColumnSettings.vue'
import RequirementStatusTag from '../components/RequirementStatusTag.vue'
import WorkitemDetailDialog from '../components/WorkitemDetailDialog.vue'
import { api, action, explain, type Page, type Row } from '../api/client'
import { requirementColumnValue, type RequirementColumn } from '../api/requirementFields'

const auth = useAuth()
const exportOpen = ref(false)
const route = useRoute()
const viewPath = route.path
const view = viewPath === '/requirements/follow' ? 'follow' : 'all'
const projects = ref<Row[]>([]), projectId = ref(''), projectsReady = ref(false)
const rows = ref<Row[]>([]), total = ref(0), page = ref(1), loading = ref(true)
const queryError = ref('')
const dialog = ref(false), detailId = ref('')
const columns = ref<RequirementColumn[]>([]), settingsOpen = ref(false)
const visibleColumns = computed(() => columns.value.filter(column => column.fixed || column.visible))
const scopeName = computed(() => projects.value.find(project => project.id === projectId.value)?.name || projectId.value || '全部可见项目')
const widths: Record<string, number> = { subject: 245, serialNumber: 135, priority: 105, sourceStatus: 110, ownerName: 110, sourceModified: 190, firstSyncedAt: 190 }
const statusOptions = ref<string[]>([])
const peopleFields = [
  { key: 'frontendDeveloper', label: '前端开发' },
  { key: 'backendDeveloper', label: '后端开发' },
  { key: 'owner', label: '负责人' },
  { key: 'testOwner', label: '测试负责人' },
] as const
type FilterTextKey = typeof peopleFields[number]['key'] | 'title' | 'q' | 'plannedFinishFrom' | 'plannedFinishTo'
type QueryFilters = Partial<Record<FilterTextKey, string>> & { status?: string[] }
const filters = reactive({ title: '', frontendDeveloper: '', backendDeveloper: '', owner: '', testOwner: '', status: [] as string[] })
const includeNumber = ref(false)
const plannedFinish = ref<[string, string] | null>(null)
const appliedFilters = ref<QueryFilters>({})
const filtersReady = ref(view === 'all'), savingFilters = ref(false), saveError = ref('')
let projectScope = new AbortController()
let activeQuery: AbortController | undefined
let unmounted = false

function showListError(message: string) {
  rows.value = []
  total.value = 0
  columns.value = []
  queryError.value = message
}
async function load() {
  if (!projectsReady.value || !filtersReady.value) return
  activeQuery?.abort()
  const query = new AbortController()
  activeQuery = query
  loading.value = true
  queryError.value = ''
  try {
    const { data } = await api.get<Page & { columns: RequirementColumn[]; statusOptions: string[] }>('/requirements', {
      params: { view, page: page.value, projectId: projectId.value, ...appliedFilters.value },
      paramsSerializer: { indexes: null },
      signal: query.signal,
    })
    if (query.signal.aborted) return
    if (!Array.isArray(data.columns) || !data.columns.length || !Array.isArray(data.statusOptions)) {
      showListError('需求列表配置尚未就绪，请稍后重试。')
      return
    }
    rows.value = data.items
    total.value = data.total
    columns.value = data.columns
    statusOptions.value = data.statusOptions
  } catch (error) {
    if (!query.signal.aborted) showListError('需求查询失败，' + explain(error))
  } finally {
    if (!query.signal.aborted) loading.value = false
  }
}

function firstPage() {
  page.value = 1
  return load()
}
async function changeProject() {
  projectScope.abort()
  projectScope = new AbortController()
  activeQuery?.abort()
  settingsOpen.value = false
  dialog.value = false
  rows.value = []
  total.value = 0
  columns.value = []
  statusOptions.value = []
  page.value = 1
  if (view === 'all') {
    filters.status = []
    delete appliedFilters.value.status
    return load()
  }
  const { signal } = projectScope
  savingFilters.value = false
  saveError.value = ''
  queryError.value = ''
  loading.value = true
  filtersReady.value = false
  appliedFilters.value = {}
  setDraft({})
  try {
    const { data } = await api.get<{ filters: QueryFilters | null }>('/requirements/follow-query', {
      params: { projectId: projectId.value }, signal,
    })
    if (signal.aborted) return
    const saved = data.filters || {}
    setDraft(saved)
    appliedFilters.value = saved
    filtersReady.value = true
  } catch (error) {
    if (!signal.aborted) {
      showListError('跟进查询条件读取失败，' + explain(error))
      loading.value = false
    }
    return
  }
  return load()
}
function refresh() {
  return filtersReady.value ? load() : changeProject()
}
function columnsSaved() {
  settingsOpen.value = false
  return load()
}
function changePage(value: number) {
  if (page.value === value) return
  page.value = value
  return load()
}
function draftQuery(): QueryFilters {
  const params: QueryFilters = {}
  const title = filters.title.trim()
  if (title) params[includeNumber.value ? 'q' : 'title'] = title
  if (filters.status.length) params.status = [...filters.status]
  for (const { key } of peopleFields) {
    const value = filters[key].trim()
    if (value) params[key] = value
  }
  if (plannedFinish.value?.length === 2) {
    const [from, to] = plannedFinish.value
    if (from) params.plannedFinishFrom = from
    if (to) params.plannedFinishTo = to
  }
  return params
}
function setDraft(saved: QueryFilters) {
  filters.title = saved.q || saved.title || ''
  includeNumber.value = Boolean(saved.q)
  for (const { key } of peopleFields) filters[key] = saved[key] || ''
  filters.status = [...(saved.status || [])]
  plannedFinish.value = saved.plannedFinishFrom || saved.plannedFinishTo
    ? [saved.plannedFinishFrom || '', saved.plannedFinishTo || ''] : null
}
function search() {
  if (!filtersReady.value || savingFilters.value) return
  appliedFilters.value = draftQuery()
  return firstPage()
}
function clearFilters() {
  setDraft({})
  return search()
}
async function saveFilters() {
  if (!filtersReady.value || savingFilters.value) return
  const { signal } = projectScope
  const query = draftQuery()
  const saved = Object.keys(query).length ? query : null
  saveError.value = ''
  savingFilters.value = true
  try {
    await api.put('/requirements/follow-query', { filters: saved }, { params: { projectId: projectId.value }, signal })
    if (signal.aborted) return
    appliedFilters.value = query
    ElMessage.success(saved ? '已保存当前查询条件' : '已清除保存的查询条件')
    return firstPage()
  } catch (error) {
    if (!signal.aborted) saveError.value = explain(error)
  } finally { if (!signal.aborted) savingFilters.value = false }
}
function open(row: Row) {
  detailId.value = row.id
  dialog.value = true
}

async function loadProjects() {
  const all: Row[] = []
  for (let page = 1; !unmounted; page++) {
    const { data } = await api.get<Page>('/projects/options', { params: { pageSize: 200, page } })
    all.push(...data.items)
    if (all.length >= data.total || !data.items.length) break
  }
  projects.value = all
}
function selectRouteProject() {
  const requested = route.query.projectId
  const explicitId = Array.isArray(requested) ? requested[0] : requested
  const eligible = projects.value.filter(project => project.defaultEligible)
  const named = eligible.filter(project => /^crm(?:\s*项目)?$/i.test(project.name?.trim() || ''))
  const matches = named.length ? named : eligible.filter(project => /^crm$/i.test(project.code?.trim() || ''))
  projectId.value = explicitId ?? (matches.length === 1 ? matches[0].id : '')
  return changeProject()
}
watch(() => route.query.projectId, () => { if (projectsReady.value && route.path === viewPath) selectRouteProject() })
onMounted(async () => {
  await action(loadProjects)
  if (unmounted) return
  projectsReady.value = true
  await selectRouteProject()
})
onUnmounted(() => { unmounted = true; projectScope.abort(); activeQuery?.abort() })
</script>
<template>
  <PageHeading section="需求管理" :title="String(route.meta.title)" :description="String(route.meta.description)">
    <div class="project-scope">
      <label for="requirement-project">项目</label>
      <el-select id="requirement-project" v-model="projectId" filterable clearable value-on-clear=""
        placeholder="全部可见项目" :disabled="!projectsReady" @change="changeProject">
        <el-option label="全部可见项目" value="" />
        <el-option v-for="project in projects" :key="project.id" :value="project.id" :label="project.name" />
      </el-select>
    </div>
    <el-button v-if="view === 'all' && auth.user?.adminFlag" type="primary" @click="exportOpen = true">写入飞书</el-button>
    <el-button :disabled="!projectsReady || (!filtersReady && loading)" @click="refresh">刷新</el-button>
  </PageHeading>
  <section class="table-panel requirement-filter-panel" aria-label="筛选条件">
    <el-form class="requirement-filters" label-position="top" :disabled="!projectsReady || !filtersReady || savingFilters" @submit.prevent="search">
      <el-form-item label="需求标题" for="requirement-title">
        <el-input id="requirement-title" v-model="filters.title" aria-label="需求标题" clearable :placeholder="includeNumber ? '输入标题或编号' : '输入标题关键词'">
          <template #append><el-checkbox v-model="includeNumber" size="small">含编号</el-checkbox></template>
        </el-input>
      </el-form-item>
      <el-form-item label="需求状态">
        <el-select v-model="filters.status" multiple clearable placeholder="全部状态">
          <template #tag="{ data, deleteTag, selectDisabled }">
            <RequirementStatusTag v-for="item in data" :key="item.value" :status="String(item.value)"
              :closable="!selectDisabled" @close="deleteTag($event, item)" />
          </template>
          <el-option v-for="status in statusOptions" :key="status" :label="status" :value="status">
            <RequirementStatusTag :status="status" />
          </el-option>
        </el-select>
      </el-form-item>
      <el-form-item v-for="field in peopleFields" :key="field.key" :label="field.label">
        <el-input v-model="filters[field.key]" clearable placeholder="输入姓名" />
      </el-form-item>
      <el-form-item label="计划完成时间">
        <el-date-picker v-model="plannedFinish" type="daterange" value-format="YYYY-MM-DD" range-separator="至"
          :start-placeholder="(!plannedFinish?.[1] && plannedFinish?.[0]) || '开始日期'"
          :end-placeholder="(!plannedFinish?.[0] && plannedFinish?.[1]) || '结束日期'" clearable />
      </el-form-item>
      <div class="filter-actions">
        <el-button type="primary" native-type="submit">查询</el-button>
        <el-button @click="clearFilters">重置</el-button>
        <el-button v-if="view === 'follow'" link type="primary" :loading="savingFilters" @click="saveFilters">保存当前查询条件</el-button>
      </div>
    </el-form>
    <div v-if="saveError" class="query-error" role="alert">
      <span>查询条件保存失败，{{ saveError }}</span>
      <el-button size="small" @click="saveFilters">重试保存</el-button>
    </div>
  </section>
  <section class="table-panel" aria-labelledby="requirement-list-heading">
    <div class="panel-title">
      <h2 id="requirement-list-heading">历史需求</h2>
      <div class="list-actions">
        <span v-if="!queryError && !loading" class="muted">共 {{ total }} 条</span>
        <el-button size="small" :disabled="loading || !columns.length" @click="settingsOpen = true">列设置</el-button>
      </div>
    </div>
    <div v-if="queryError" class="query-error" role="alert">
      <span>{{ queryError }}</span>
      <el-button size="small" @click="refresh">重试</el-button>
    </div>
    <el-table v-else :data="rows" v-loading="loading" :empty-text="Object.keys(appliedFilters).length ? '没有符合筛选条件的需求' : '暂无历史需求'">
      <el-table-column v-for="column in visibleColumns" :key="column.key" :column-key="column.key" :label="column.label"
        :min-width="widths[column.key] || 145" show-overflow-tooltip>
        <template #default="{ row }">
          <el-button v-if="column.key === 'subject'" link type="primary" @click="open(row)">{{ row.subject }}</el-button>
          <RequirementStatusTag v-else-if="column.key === 'sourceStatus'" :status="row.sourceStatus" />
          <el-tag v-else-if="column.key === 'relationsSyncedAt' && row.relationsStale" type="warning">待重试</el-tag>
          <span v-else>{{ requirementColumnValue(row, column) }}</span>
        </template>
      </el-table-column>
    </el-table>
    <div v-if="total" class="pagination">
      <el-pagination :current-page="page" :total="total" :page-size="20" layout="total, prev, pager, next" @update:current-page="changePage" />
    </div>
  </section>
  <FeishuExportDialog v-if="exportOpen && view === 'all' && auth.user?.adminFlag" :project-id="projectId"
    :project-name="scopeName" @close="exportOpen = false" />
  <RequirementColumnSettings v-if="settingsOpen" :columns="columns" :project-id="projectId" :project-name="scopeName" :view="view"
    @close="settingsOpen = false" @saved="columnsSaved" />
  <WorkitemDetailDialog v-model="dialog" :item-id="detailId" kind="requirement" />
</template>

<style scoped>
.project-scope { display: flex; gap: 8px; align-items: center; font-size: 14px; }
.project-scope label { white-space: nowrap; }
.project-scope .el-select { width: clamp(120px, 16vw, 220px); }
.requirement-filter-panel { container-type: inline-size; margin-bottom: 16px; }
.requirement-filters { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px 16px; padding: 14px 18px; }
.requirement-filters .el-form-item { min-width: 0; margin: 0; }
.requirement-filters :deep(.el-form-item__label) { margin-bottom: 4px; line-height: 18px; font-size: 13px; }
.requirement-filters :deep(.el-input-group__append) { padding: 0 10px; }
.requirement-filters :deep(.el-date-editor) { width: 100%; min-width: 0; }
.filter-actions { display: flex; flex-wrap: wrap; align-self: end; justify-content: flex-end; gap: 4px 8px; }
.filter-actions .el-button { margin-left: 0; }
.list-actions { display: flex; align-items: center; gap: 12px; }
.query-error { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; padding: 8px 20px 20px; color: var(--el-color-danger); font-size: 14px; }
@container (min-width: 661px) and (max-width: 880px) {
  .requirement-filters { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) minmax(196px, 1.2fr) minmax(0, 1fr); column-gap: 10px; }
}
@container (max-width: 880px) {
  .requirement-filters :deep(.el-range-editor.el-input__wrapper) { padding-inline: 5px; }
  .requirement-filters :deep(.el-range-input) { flex: 1; min-width: 0; font-size: 12px; }
  .requirement-filters :deep(.el-range-separator) { flex: none; padding-inline: 2px; }
}
@container (max-width: 660px) { .requirement-filters { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@container (max-width: 380px) { .requirement-filters { grid-template-columns: minmax(0, 1fr); padding-inline: 12px; } }
.requirement-extra { margin: 18px 0; }
.requirement-extra-value { white-space: pre-wrap; overflow-wrap: anywhere; }
</style>
