<script setup lang="ts">
import { useAuth } from '../stores/auth'
import { defineAsyncComponent, onMounted, onUnmounted, ref } from 'vue'
import { query, explain, type Page, type Row } from '../api/client'
import { requirementFieldValue } from '../api/requirementFields'
import RequirementStatusTag from './RequirementStatusTag.vue'

const auth = useAuth()
const WorkitemDetailDialog = defineAsyncComponent(() => import('./WorkitemDetailDialog.vue'))

const defaultStatus = '进行中'
const pageSize = 10
const keyword = ref('')
const status = ref(defaultStatus)
const statusOptions = ref([defaultStatus])
const rows = ref<Row[]>([])
const page = ref(1)
const total = ref(0)
const loading = ref(true)
const error = ref('')
const detailId = ref('')
const detailOpen = ref(false)
let applied = { q: '', status: defaultStatus }
let request: AbortController | undefined

async function load(targetPage: number) {
  request?.abort()
  const current = new AbortController()
  request = current
  page.value = targetPage
  loading.value = true
  error.value = ''
  try {
    const { data } = await query<Page & { statusOptions: string[] }>('/requirements', {
      departmentId: auth.activeDepartment?.id, ...applied, page: targetPage, pageSize, includeVersions: true, summary: true,
    }, { signal: current.signal })
    if (current.signal.aborted) return
    rows.value = data.items
    total.value = data.total
    statusOptions.value = [...new Set([defaultStatus, ...data.statusOptions])]
  } catch (cause) {
    if (current.signal.aborted) return
    rows.value = []
    total.value = 0
    error.value = explain(cause)
  } finally {
    if (!current.signal.aborted) loading.value = false
  }
}

function search() {
  applied = { q: keyword.value.trim(), status: status.value }
  return load(1)
}

function reset() {
  keyword.value = ''
  status.value = defaultStatus
  return search()
}

function openDetail(id: string) {
  detailId.value = id
  detailOpen.value = true
}

onMounted(() => load(1))
onUnmounted(() => request?.abort())
</script>

<template>
  <section aria-labelledby="task-workbench-title">
    <h2 class="hub-section-title" id="task-workbench-title">任务工作台</h2>
    <div class="table-panel">
      <el-form class="task-filters" label-position="top" aria-label="筛选需求" @submit.prevent="search">
        <el-form-item label="关键词" for="task-query">
          <el-input id="task-query" v-model="keyword" placeholder="需求名称或编号" clearable @clear="search" />
        </el-form-item>
        <el-form-item label="需求状态">
          <el-select v-model="status" placeholder="全部状态" @change="search">
            <el-option label="全部状态" value="" />
            <el-option v-for="item in statusOptions" :key="item" :value="item" :label="item" />
          </el-select>
        </el-form-item>
        <div><el-button type="primary" native-type="submit">筛选</el-button><el-button @click="reset">重置</el-button></div>
      </el-form>
      <div v-if="error" class="task-error" role="alert">
        <span>需求查询失败，{{ error }}</span><el-button @click="load(page)">重试</el-button>
      </div>
      <div v-else v-loading="loading" class="task-results" :aria-busy="loading">
        <p class="task-count" role="status">{{ loading ? '正在查询…' : `共 ${total} 条需求` }}</p>
        <table v-if="rows.length" aria-label="需求列表">
          <thead>
            <tr><th scope="col">需求</th><th scope="col">所属项目</th><th scope="col">版本</th><th scope="col">需求状态</th><th scope="col">负责人</th></tr>
          </thead>
          <tbody>
            <tr v-for="item in rows" :key="item.id">
              <td>
                <button class="task-name" type="button" @click="openDetail(item.id)">{{ item.subject || item.serialNumber || item.externalId }}</button>
                <span v-if="item.subject" class="task-id">{{ item.serialNumber || item.externalId }}</span>
              </td>
              <td data-label="所属项目">{{ item.projectName }}</td>
              <td data-label="版本">{{ requirementFieldValue(item.versions, 'MULTI_SELECT') }}</td>
              <td data-label="需求状态"><RequirementStatusTag :status="item.sourceStatus" /></td>
              <td data-label="负责人">{{ item.ownerName || '未分配' }}</td>
            </tr>
          </tbody>
        </table>
        <p v-else-if="!loading" class="task-empty">没有符合筛选条件的需求</p>
        <div v-if="total > pageSize" class="pagination">
          <el-pagination :current-page="page" :total="total" :page-size="pageSize" :pager-count="5"
            layout="prev, pager, next" @update:current-page="load" />
        </div>
      </div>
    </div>
    <WorkitemDetailDialog @changed="load(page)" v-if="detailId" v-model="detailOpen" :item-id="detailId" kind="requirement" />
  </section>
</template>

<style scoped>
.task-filters { display: grid; grid-template-columns: minmax(0, 320px) minmax(0, 150px) auto; align-items: end; gap: 12px; padding: 16px 18px; border-bottom: 1px solid #dbe2e9; }
.task-filters .el-form-item { min-width: 0; margin: 0; }
.task-filters :deep(.el-form-item__label) { margin-bottom: 4px; font-size: 12px; font-weight: 600; color: #4a5c73; }
.task-count { margin: 0; padding: 10px 18px; color: #57667b; font-size: 12px; }
.task-error { display: flex; gap: 12px; align-items: center; padding: 20px; color: var(--el-color-danger); }
.task-empty { margin: 0; text-align: center; padding: 28px 16px; font-size: 14px; color: #57667b; }
.task-results { min-height: 100px; }
table { table-layout: fixed; width: 100%; border-collapse: collapse; font-size: 13px; }
th, td { padding: 12px 18px; text-align: left; overflow-wrap: anywhere; line-height: 1.6; }
th { background: #f2f5f9; color: #4a5c73; font-size: 12px; }
th:first-child { width: 36%; }
td { border-top: 1px solid #dbe2e9; }
.task-name { background: none; border: none; padding: 0; color: #243c74; cursor: pointer; text-align: left; font-weight: 600; }
.task-name:hover { text-decoration: underline; }
.task-id { display: block; color: #57667b; font-size: 12px; }
@media (max-width: 760px) {
  .task-filters { padding: 12px; grid-template-columns: minmax(0, 1fr) auto; }
  .task-filters .el-form-item:first-child { grid-column: 1 / -1; }
  .task-count { padding-inline: 12px; }
  table, tbody { display: block; }
  thead { position: absolute; clip-path: inset(50%); width: 1px; height: 1px; overflow: hidden; }
  tr { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; padding: 12px; border-top: 1px solid #dbe2e9; }
  td { padding: 0; border: 0; }
  td:first-child { grid-column: 1 / -1; }
  td[data-label]::before { content: attr(data-label); display: block; font-size: 11px; color: #57667b; }
  .pagination { padding-inline: 0; justify-content: center; }
}
</style>
