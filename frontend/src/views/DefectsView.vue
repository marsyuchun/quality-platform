<script setup lang="ts">
import { useAuth } from '../stores/auth'
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import PageHeading from '../components/PageHeading.vue'
import RequirementStatusTag from '../components/RequirementStatusTag.vue'
import WorkitemDetailDialog from '../components/WorkitemDetailDialog.vue'
import { query, explain, isNotFound, time, type Page, type Row } from '../api/client'

const auth = useAuth()
const route = useRoute()
const projects = ref<Row[]>([]), projectId = ref(''), projectsReady = ref(false), projectError = ref('')
const unavailable = computed(() => !!projectId.value && !projects.value.some(p => p.id === projectId.value))
const rows = ref<Row[]>([]), total = ref(0), page = ref(1), loading = ref(false), queryError = ref('')
const q = ref(''), status = ref(''), statusOptions = ref<string[]>([])
const applied = ref({ q: '', status: '' })
const dialog = ref(false), detailId = ref('')
const projectRequest = new AbortController()
let activeQuery: AbortController | undefined

async function load() {
  if (!projectsReady.value) return
  activeQuery?.abort()
  const request = new AbortController()
  activeQuery = request
  loading.value = true
  queryError.value = ''
  rows.value = []
  total.value = 0
  if (unavailable.value) {
    loading.value = false
    queryError.value = '原项目不可用，请重新选择项目'
    return
  }
  try {
    const { data } = await query<Page & { statusOptions: string[] }>('/defects', {
      departmentId: auth.activeDepartment?.id, projectId: projectId.value || undefined,
      ...applied.value, page: page.value, pageSize: 20,
    }, { signal: request.signal })
    if (request.signal.aborted) return
    rows.value = data.items
    total.value = data.total
    statusOptions.value = data.statusOptions || []
  } catch (error) {
    if (request.signal.aborted) return
    if (projectId.value && isNotFound(error)) {
      projects.value = projects.value.filter(p => p.id !== projectId.value)
      statusOptions.value = []
      queryError.value = '原项目不可用，请重新选择项目'
    } else queryError.value = '缺陷查询失败，' + explain(error)
  } finally { if (!request.signal.aborted) loading.value = false }
}
function search() {
  applied.value = { q: q.value.trim(), status: status.value }
  page.value = 1
  return load()
}
function clearFilters() {
  q.value = ''
  status.value = ''
  return search()
}
function changeProject() {
  dialog.value = false
  status.value = ''
  statusOptions.value = []
  return search()
}
function changePage(value: number) {
  if (page.value === value) return
  page.value = value
  return load()
}
function open(row: Row) {
  detailId.value = row.id
  dialog.value = true
}
async function loadProjects() {
  projectError.value = ''
  const all: Row[] = []
  try {
    for (let projectPage = 1; !projectRequest.signal.aborted; projectPage++) {
      const { data } = await query<Page>('/projects/options', {
        departmentId: auth.activeDepartment?.id, pageSize: 200, page: projectPage,
      }, { signal: projectRequest.signal })
      all.push(...data.items)
      if (all.length >= data.total || !data.items.length) break
    }
    if (projectRequest.signal.aborted) return
    projects.value = all
    projectsReady.value = true
    selectRouteProject()
    return load()
  } catch (error) {
    if (!projectRequest.signal.aborted) projectError.value = '项目读取失败，' + explain(error)
  }
}
function selectRouteProject() {
  const requested = route.query.projectId
  // An unavailable bookmark must not silently change into an unfiltered query.
  projectId.value = Array.isArray(requested) ? '__invalid__' : requested || ''

}
watch(() => route.query.projectId, () => {
  if (!projectsReady.value || !route.matched.some(record => record.path === '/defects')) return
  selectRouteProject()
  void changeProject()
})
onMounted(loadProjects)
onUnmounted(() => { projectRequest.abort(); activeQuery?.abort() })
</script>

<template>
  <PageHeading section="缺陷管理" title="缺陷管理" description="查看历史缺陷、字段和关联需求">
    <div class="project-scope"><label for="defect-project">项目</label>
      <el-select id="defect-project" v-model="projectId" filterable clearable value-on-clear="" placeholder="全部可见项目" :disabled="!projectsReady" @change="changeProject">
        <el-option v-if="unavailable" :value="projectId" label="原项目不可用" disabled />
        <el-option label="全部可见项目" value="" /><el-option v-for="project in projects" :key="project.id" :value="project.id" :label="project.name" />
      </el-select>
    </div>
    <el-button :disabled="!projectsReady" @click="load">刷新</el-button>
  </PageHeading>
  <div v-if="projectError" class="query-error" role="alert"><span>{{ projectError }}</span><el-button @click="loadProjects">重试</el-button></div>
  <section class="table-panel">
    <div class="panel-title"><h2>历史缺陷</h2><span v-if="!loading && !queryError" class="muted">共 {{ total }} 条</span></div>
    <el-form class="defect-filters" label-position="top" :disabled="!projectsReady || unavailable" @submit.prevent="search">
      <el-form-item label="缺陷标题或编号" for="defect-query"><el-input id="defect-query" v-model="q" placeholder="输入标题或编号关键词" clearable /></el-form-item>
      <el-form-item label="缺陷状态"><el-select v-model="status" clearable value-on-clear="" placeholder="全部状态"><el-option label="全部状态" value="" /><el-option v-for="option in statusOptions" :key="option" :label="option" :value="option"><RequirementStatusTag :status="option" /></el-option></el-select></el-form-item>
      <div class="filter-actions"><el-button type="primary" native-type="submit">查询</el-button><el-button @click="clearFilters">重置</el-button></div>
    </el-form>
    <div v-if="queryError" class="query-error" role="alert"><span>{{ queryError }}</span><el-button v-if="!unavailable" @click="load">重试</el-button></div>
    <el-table v-else :data="rows" v-loading="loading" row-key="id" :empty-text="applied.q || applied.status ? '没有符合筛选条件的缺陷' : '暂无历史缺陷'">
      <el-table-column label="缺陷名称 / 编号" min-width="280"><template #default="{ row }"><el-button link type="primary" class="defect-link" @click="open(row)">{{ row.subject }}</el-button><div class="cell-caption">{{ row.serialNumber || row.externalId }}</div></template></el-table-column>
      <el-table-column label="所属部门" min-width="145"><template #default="{ row }">{{ row.departmentName || '所有登录用户' }}</template></el-table-column>
      <el-table-column label="所属项目" prop="projectName" min-width="150" />
      <el-table-column label="状态" min-width="120"><template #default="{ row }"><RequirementStatusTag :status="row.sourceStatus" /></template></el-table-column>
      <el-table-column label="负责人" min-width="110"><template #default="{ row }">{{ row.ownerName || '未分配' }}</template></el-table-column>
      <el-table-column label="云效修改时间" min-width="190"><template #default="{ row }">{{ time(row.sourceModified) }}</template></el-table-column>
      <el-table-column label="平台同步时间" min-width="190"><template #default="{ row }">{{ time(row.syncedAt) }}</template></el-table-column>
    </el-table>
    <div v-if="total" class="pagination"><el-pagination :current-page="page" :total="total" :page-size="20" layout="total, prev, pager, next" @update:current-page="changePage" /></div>
  </section>
  <WorkitemDetailDialog @changed="load()" v-model="dialog" :item-id="detailId" kind="defect" />
</template>

<style scoped>
.project-scope { display: flex; gap: 8px; align-items: center; font-size: 14px; }
.project-scope label { white-space: nowrap; }
.project-scope .el-select { width: clamp(120px, 16vw, 220px); }
.defect-filters { display: grid; grid-template-columns: minmax(200px, 2fr) minmax(160px, 1fr) auto; align-items: end; gap: 16px; padding: 4px 20px 20px; }
.defect-filters .el-form-item { min-width: 0; margin: 0; }
.filter-actions { display: flex; padding-bottom: 1px; }
.query-error { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; padding: 12px 20px 20px; color: var(--el-color-danger); font-size: 14px; }
.defect-link { height: auto; white-space: normal; text-align: left; line-height: 1.6; }
@media (max-width: 760px) { .defect-filters { grid-template-columns: minmax(0, 1fr); } }
</style>
