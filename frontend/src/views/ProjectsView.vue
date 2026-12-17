<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import PageHeading from '../components/PageHeading.vue'
import { api, explain, time, type Page, type Row } from '../api/client'

const rows = ref<Row[]>([]), total = ref(0), page = ref(1), q = ref(''), query = ref('')
const loading = ref(false), error = ref('')
let request: AbortController | undefined

async function load() {
  request?.abort()
  const current = new AbortController()
  request = current
  loading.value = true
  error.value = ''
  try {
    const { data } = await api.get<Page>('/projects', {
      params: { page: page.value, pageSize: 20, q: query.value }, signal: current.signal,
    })
    if (current.signal.aborted) return
    rows.value = data.items
    total.value = data.total
  } catch (cause) {
    if (!current.signal.aborted) {
      error.value = explain(cause)
      rows.value = []
      total.value = 0
    }
  } finally {
    if (!current.signal.aborted) loading.value = false
  }
}

function search() {
  query.value = q.value.trim()
  page.value = 1
  return load()
}
onMounted(load)
onUnmounted(() => request?.abort())
</script>
<template>
  <PageHeading title="项目管理" section="系统管理" description="查看可见项目及其更新时间" />
  <section class="table-panel">
    <div class="filter-bar">
      <el-input v-model="q" aria-label="项目编号" placeholder="搜索项目编号" clearable @keyup.enter="search" @clear="search" />
      <el-button @click="search">查询</el-button><el-button @click="load">刷新</el-button>
    </div>
    <p v-if="error" role="alert">项目查询失败，{{ error }}</p>
    <el-table v-else :data="rows" v-loading="loading" :empty-text="query ? '没有符合条件的项目' : '暂无项目'">
      <el-table-column label="项目编号" min-width="200"><template #default="{ row }">{{ row.projectNumber || '—' }}</template></el-table-column>
      <el-table-column label="更新时间" min-width="180"><template #default="{ row }">{{ time(row.syncedAt) }}</template></el-table-column>
    </el-table>
    <div class="pagination"><el-pagination v-model:current-page="page" :total="total" :page-size="20" layout="total, prev, pager, next" @current-change="load" /></div>
  </section>
</template>
