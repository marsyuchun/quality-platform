<script setup lang="ts">
import { computed, onMounted, onScopeDispose, ref, shallowRef } from 'vue'
import type { CaseDetail, CaseRow, Catalog, Page, Scope, Stage } from '../automation/model'
import { getCase, stageTitles, useServiceOptions, type CaseAction } from '../automation/cases'
import { message, useAutomation, useCompactList } from '../automation/useAutomation'
import { ElMessage } from '../ui'
import AutomationCaseDialog from './AutomationCaseDialog.vue'
import AutomationCaseVersions from './AutomationCaseVersions.vue'
import AutomationEnvironmentDialog from './AutomationEnvironmentDialog.vue'

const props = defineProps<{ scope: Scope; catalog: Catalog }>()
const emit = defineEmits<{ refresh: [] }>()
const compact = useCompactList()
const { items: services, loading: loadingServices, error: serviceError, load: loadServices } = useServiceOptions(props.scope)
const page = ref(1)
const query = ref(''), serviceId = ref(''), stage = ref<Stage>()
const filters = shallowRef<{ q?: string; serviceId?: string; stage?: Stage }>({})
const { data, loading, error, load } = useAutomation<Page<CaseRow>>('cases', { items: [], total: 0 },
  () => ({ ...props.scope, ...filters.value, page: page.value, pageSize: 20 }))
const rows = computed(() => data.value.items.map(row => ({ ...row, display: row.activeVersion || row.pendingVersion })))
const filterApplied = computed(() => Object.values(filters.value).some(Boolean))
const configuration = ref(false)
const editing = shallowRef<{ row?: CaseRow; preview: boolean }>()
const versions = shallowRef<{ row: CaseDetail; action: CaseAction | 'history' }>()
const opening = ref('')
const signal = new AbortController()
onScopeDispose(() => signal.abort())
onMounted(() => { void loadServices(); void load() })

function search(reset = false) {
  if (reset) {
    query.value = serviceId.value = ''
    stage.value = undefined
  }
  filters.value = { q: query.value.trim() || undefined, serviceId: serviceId.value || undefined, stage: stage.value || undefined }
  page.value = 1
  void load()
}
function refresh() {
  void loadServices()
  void load()
  emit('refresh')
}
function saved() {
  const created = editing.value && !editing.value.row
  editing.value = versions.value = undefined
  if (created) search(true)
  else if (data.value.items.length === 1 && page.value > 1) { page.value--; void load() }
  else void load()
}
async function open(row: CaseRow, action: CaseAction | 'history' | 'edit' | 'preview') {
  if (opening.value) return
  opening.value = row.id
  try {
    const detail = await getCase(props.scope, row.id, signal.signal)
    if (signal.signal.aborted) return
    if (detail.revision !== row.revision && action !== 'history') {
      ElMessage.warning('该用例已变更，已刷新列表，请重新选择')
      refresh()
      return
    }
    if (action === 'edit' || action === 'preview') {
      editing.value = { row: detail, preview: action === 'preview' }
    } else versions.value = { row: detail, action }
  } catch (cause) {
    if (!signal.signal.aborted) ElMessage.error(message(cause))
  } finally { opening.value = '' }
}
</script>

<template>
  <div class="automation-actions">
    <el-button :disabled="loadingServices || !services.length" @click="configuration = true">服务环境配置</el-button>
    <el-button type="primary" :disabled="loadingServices || !services.length" @click="editing = { preview: false }">＋ 新增用例</el-button>
  </div>
  <section class="table-panel cases" aria-label="接口用例">
    <div class="panel-title">
      <h2>接口用例 <span class="muted">{{ data.total }}</span></h2>
      <el-button type="primary" link :loading="loading || loadingServices" @click="refresh">刷新</el-button>
    </div>
    <form class="filters" @submit.prevent="search()">
      <el-input v-model="query" placeholder="搜索用例名称或路径" aria-label="用例名称或路径" maxlength="80" clearable @clear="search()" />
      <el-select v-model="serviceId" aria-label="筛选服务" filterable clearable placeholder="全部服务" @change="search()">
        <el-option v-for="item in services" :key="item.id" :value="item.id" :label="item.name" />
      </el-select>
      <el-select v-model="stage" aria-label="筛选版本状态" clearable placeholder="全部状态" @change="search()">
        <el-option v-for="(title, id) in stageTitles" :key="id" :value="id" :label="title" />
      </el-select>
      <el-button type="primary" native-type="submit">搜索</el-button>
      <el-button @click="search(true)">重置</el-button>
    </form>
    <el-alert v-if="error || serviceError" type="warning" :title="error || serviceError" :closable="false" />
    <el-table v-else v-loading="loading || !!opening" :data="rows" row-key="id">
      <el-table-column label="用例名称" min-width="134">
        <template #default="{ row }">
          <button class="case-name" @click="open(row, 'history')">{{ row.name }}</button>
          <template v-if="compact">
            <div class="cell-caption">{{ row.activeVersion ? 'V' + row.activeVersion.versionNo + ' 生效中' : '尚未发布' }} · {{ row.display.serviceName }}</div>
            <code>{{ row.display.template.method }} {{ row.display.template.path }}</code>
            <div v-if="row.pendingVersion" class="cell-caption">
              V{{ row.pendingVersion.versionNo }} {{ stageTitles[row.pendingVersion.stage as Stage] }} · {{ row.pendingVersion.author }}
            </div>
            <el-button type="primary" link @click="open(row, 'preview')">参数预览 · {{ row.parameterCount }} 项</el-button>
          </template>
        </template>
      </el-table-column>
      <template v-if="!compact">
        <el-table-column label="当前生效版本" width="120">
          <template #default="{ row }">
            <el-tag v-if="row.activeVersion" type="success" size="small">V{{ row.activeVersion.versionNo }} 生效中</el-tag>
            <span v-else class="cell-caption">尚未发布</span>
          </template>
        </el-table-column>
        <el-table-column label="平台服务" min-width="104" show-overflow-tooltip>
          <template #default="{ row }">{{ row.display.serviceName }}</template>
        </el-table-column>
        <el-table-column label="请求模板" min-width="180">
          <template #default="{ row }">
            <code><b>{{ row.display.template.method }}</b> {{ row.display.template.path }}</code>
          </template>
        </el-table-column>
        <el-table-column label="请求参数" width="100">
          <template #default="{ row }">
            <el-button type="primary" link @click="open(row, 'preview')">参数预览</el-button>
            <div class="cell-caption">{{ row.parameterCount }} 项 · V{{ row.display.versionNo }}</div>
          </template>
        </el-table-column>
        <el-table-column label="进行中版本" min-width="120">
          <template #default="{ row }">
            <template v-if="row.pendingVersion">
              V{{ row.pendingVersion.versionNo }}
              <el-tag :type="row.pendingVersion.stage === 'REJECTED' ? 'danger' : 'primary'" size="small">
                {{ stageTitles[row.pendingVersion.stage as Stage] }}
              </el-tag>
              <div class="cell-caption">作者 {{ row.pendingVersion.author }}</div>
            </template>
            <span v-else>—</span>
          </template>
        </el-table-column>
      </template>
      <el-table-column label="操作" :width="compact ? 112 : 210" :fixed="compact ? false : 'right'">
        <template #default="{ row }">
          <div class="actions">
            <el-button v-if="row.actions.includes('NEW_VERSION')" type="primary" link @click="open(row, 'edit')">新建版本</el-button>
            <el-button v-if="row.actions.includes('EDIT')" type="primary" link @click="open(row, 'edit')">
              {{ row.pendingVersion.stage === 'REJECTED' ? '修订草稿' : '编辑草稿' }}
            </el-button>
            <el-button v-if="row.actions.includes('SUBMIT')" type="primary" link @click="open(row, 'submit')">提交评审</el-button>
            <el-button v-if="row.actions.includes('REVIEW')" type="primary" link @click="open(row, 'review')">评审</el-button>
            <el-button v-if="row.actions.includes('PUBLISH')" type="primary" link @click="open(row, 'publish')">发布</el-button>
            <el-button type="primary" link @click="open(row, 'history')">版本记录</el-button>
          </div>
        </template>
      </el-table-column>
      <template #empty>
        <div v-if="!loading && !loadingServices" class="empty">
          <template v-if="!services.length">
            <p>请先在当前业务线维护服务，再新增接口用例。</p>
            <el-button type="primary" plain @click="$router.push('/automation/api/services')">去服务管理</el-button>
          </template>
          <template v-else-if="filterApplied">
            <p>没有符合条件的用例</p>
            <el-button type="primary" link @click="search(true)">清空筛选</el-button>
          </template>
          <p v-else>当前业务线尚无接口用例。请先创建草稿，由其他成员评审后发布。</p>
        </div>
      </template>
    </el-table>
    <div v-if="data.total" class="pagination">
      <el-pagination v-model:current-page="page" :total="data.total" :page-size="20" :pager-count="5"
        layout="total, prev, pager, next" @current-change="load" />
    </div>
  </section>
  <AutomationCaseDialog v-if="editing" v-bind="editing" :scope="scope" :catalog="catalog" :services="services"
    @saved="saved" @refresh="emit('refresh')" @close="editing = undefined" />
  <AutomationCaseVersions v-if="versions" v-bind="versions" :scope="scope" :catalog="catalog"
    @saved="saved" @close="versions = undefined" />
  <AutomationEnvironmentDialog v-if="configuration" service-mode :scope="scope" :catalog="catalog"
    @close="configuration = false" @refresh="emit('refresh')" />
</template>

<style scoped>
.filters { display: grid; grid-template-columns: minmax(165px, 1.5fr) repeat(2, minmax(115px, 1fr)) auto auto;
  gap: 10px; padding: 0 18px 16px; }
.filters .el-button + .el-button, .actions .el-button + .el-button { margin: 0; }
.cases :deep(.el-table .cell) { padding-inline: 12px; overflow-wrap: anywhere; }
.cases :deep(.el-table td.el-table__cell) { padding-block: 14px; }
.cases :deep(.el-table__empty-text) { width: 100%; line-height: 1.6; }
.case-name { border: 0; padding: 0; color: #315ab9; background: none; cursor: pointer; text-align: left;
  font-size: 14px; font-weight: 500; overflow-wrap: anywhere; max-width: 100%; }
.case-name:hover { text-decoration: underline; }
.actions { display: flex; align-items: center; gap: 6px 9px; flex-wrap: wrap; }
.actions .el-button { font-size: 13px; padding-inline: 0; }
code { font: 12px/1.6 ui-monospace, monospace; color: #314562; overflow-wrap: anywhere; }
code b { color: #18735e; }
.empty { padding: 24px 12px; }
@media (max-width: 760px) {
  .filters { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .filters .el-input { grid-column: 1 / -1; }
}
</style>
