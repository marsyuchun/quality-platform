<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessageBox } from 'element-plus'
import PageHeading from '../components/PageHeading.vue'
import { api, action, time, type Row, type Page } from '../api/client'
import { useAuth } from '../stores/auth'
const router = useRouter(), auth = useAuth()
const rows = ref<Row[]>([]), total = ref(0), page = ref(1), q = ref(''), onboarded = ref<boolean | ''>(''), loading = ref(false), saving = ref('')
async function load() { loading.value = true; await action(async () => { const data: Page = (await api.get('/projects', { params: { page: page.value, pageSize: 20, q: q.value, onboarded: onboarded.value === '' ? undefined : onboarded.value } })).data; rows.value = data.items; total.value = data.total }); loading.value = false }
async function search() { page.value = 1; await load() }
async function toggle(row: Row, value: boolean) {
  try { await ElMessageBox.confirm(value ? `接入「${row.name}」后，将纳入需求与关联同步范围。首次同步会建立完整基线。` : `取消接入「${row.name}」后，后续同步将跳过此项目，历史数据会保留。`, value ? '接入流水线' : '取消接入', { confirmButtonText: '确定', cancelButtonText: '取消', type: value ? 'info' : 'warning' }) } catch { return }
  saving.value = row.id
  await action(async () => { await api.put(`/projects/${row.id}/onboarding`, { enabled: value }); await load() }, value ? '项目已接入' : '已取消接入')
  saving.value = ''
}
onMounted(load)
</script>
<template>
  <PageHeading title="项目管理" section="系统管理" description="云效项目目录与流水线接入范围"><el-button @click="router.push('/scheduled/yunxiao')">前往云效任务</el-button></PageHeading>
  <div class="notice">新获取项目默认不接入；勾选接入后，才进入需求与关联同步范围。<small>再次获取项目不会覆盖接入设置，取消接入保留历史数据。</small></div>
  <section class="table-panel"><div class="panel-title"><h2>同步项目</h2><span class="muted">共 {{ total }} 个项目</span></div>
    <div class="filter-bar"><el-input v-model="q" placeholder="搜索项目名称或云效编号" clearable @keyup.enter="search" @clear="search" /><el-select v-model="onboarded" placeholder="接入状态" @change="search"><el-option label="全部状态" value="" /><el-option label="已接入" :value="true" /><el-option label="未接入" :value="false" /></el-select><el-button @click="search">查询</el-button><el-button @click="load">刷新</el-button></div>
    <el-table :data="rows" v-loading="loading" row-key="id" empty-text="暂无项目，请先配置云效令牌并获取项目">
      <el-table-column label="项目 / 云效编号" min-width="230"><template #default="{ row }"><strong>{{ row.name }}</strong><div class="cell-caption">{{ row.code || row.externalId }}</div></template></el-table-column>
      <el-table-column label="云效状态" min-width="130"><template #default="{ row }">{{ row.sourceStatus || '—' }}<el-tag v-if="!row.available" type="warning" size="small">不可访问</el-tag></template></el-table-column>
      <el-table-column label="是否接入流水线" min-width="180"><template #default="{ row }"><el-checkbox :model-value="row.pipelineEnabled" :disabled="!auth.user?.adminFlag || saving === row.id || (!row.available && !row.pipelineEnabled)" @change="(value: string | number | boolean) => toggle(row, !!value)">{{ row.pipelineEnabled ? '是 · 已接入' : '否 · 未接入' }}</el-checkbox></template></el-table-column>
      <el-table-column label="最近同步" min-width="170"><template #default="{ row }">{{ time(row.syncedAt) }}<div class="cell-caption">{{ row.requirementWatermark ? '需求进度 ' + time(row.requirementWatermark) : '需求尚未同步' }}</div></template></el-table-column>
      <el-table-column label="操作" width="100"><template #default="{ row }"><el-button link type="primary" :disabled="!row.pipelineEnabled" @click="router.push({ path: '/requirements', query: { projectId: row.id } })">查看需求</el-button></template></el-table-column>
    </el-table><div class="pagination"><el-pagination v-model:current-page="page" :total="total" :page-size="20" layout="total, prev, pager, next" @current-change="load" /></div>
  </section><p class="page-footnote">接入状态由平台管理，不修改云效项目；项目访问权限与业务角色分别授权。</p>
</template>
