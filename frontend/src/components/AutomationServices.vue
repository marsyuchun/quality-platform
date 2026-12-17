<script setup lang="ts">
import { computed, onMounted, ref, shallowRef } from 'vue'
import type { Catalog, Page, Scope, Service } from '../automation/model'
import { confirmDiscard, saveService, useScopeLabel } from '../automation/cases'
import { message, useAutomation, useCompactList } from '../automation/useAutomation'
import { useAuth } from '../stores/auth'
import { ElMessage } from '../ui'
import AutomationEnvironmentDialog from './AutomationEnvironmentDialog.vue'

const props = defineProps<{ scope: Scope; catalog: Catalog }>()
const emit = defineEmits<{ refresh: [] }>()
const auth = useAuth()
const scopeLabel = useScopeLabel(props)
const line = computed(() => props.catalog.businessLines.find(item => item.id === props.scope.businessLineId))
const compact = useCompactList()
const input = ref(''), q = ref(''), page = ref(1)
const { data, loading, error, load } = useAutomation<Page<Service>>('services', { items: [], total: 0 },
  () => ({ ...props.scope, page: page.value, q: q.value || undefined, pageSize: 20 }))
onMounted(load)

const configuration = ref<{ serviceId?: string }>()
const editing = shallowRef<Service>()
const editor = ref(false), name = ref(''), issue = ref(''), saving = ref(false)
function search(reset = false) {
  if (reset) input.value = ''
  q.value = input.value.trim()
  page.value = 1
  void load()
}
function edit(item?: Service) {
  editing.value = item
  name.value = item?.name || ''
  issue.value = ''
  editor.value = true
}
async function close() {
  if (!saving.value && await confirmDiscard(name.value !== (editing.value?.name || ''))) editor.value = false
}
async function save() {
  if (saving.value) return
  saving.value = true
  issue.value = ''
  try {
    await saveService(props.scope, name.value, editing.value)
    ElMessage.success(editing.value ? '服务已重命名' : '服务已新增，可以在用例中选择')
    editor.value = false
    search(true)
  } catch (cause) { issue.value = message(cause) }
  finally { saving.value = false }
}
</script>

<template>
  <div class="automation-actions">
    <el-button @click="configuration = {}">配置环境</el-button>
    <el-button type="primary" @click="edit()">＋ 新增服务</el-button>
  </div>
  <section class="table-panel services" aria-label="平台服务">
    <div class="panel-title">
      <h2>平台服务 <span class="muted">{{ data.total }}</span></h2>
      <el-button type="primary" link :loading="loading" @click="load(); emit('refresh')">刷新</el-button>
    </div>
    <form class="filters" @submit.prevent="search()">
      <el-input v-model="input" aria-label="服务名称" placeholder="搜索服务名称" maxlength="60" clearable @clear="search(true)" />
      <el-button type="primary" native-type="submit">搜索</el-button>
      <el-button @click="search(true)">重置</el-button>
    </form>
    <el-alert v-if="error" type="warning" :title="error" :closable="false" />
    <el-table v-else v-loading="loading" :data="data.items" row-key="id"
      :empty-text="q ? '没有符合条件的服务' : '当前业务线暂无服务，请先新增服务'">
      <el-table-column label="平台服务" min-width="132">
        <template #default="{ row }">
          <strong>{{ row.name }}</strong>
          <div v-if="compact" class="cell-caption">{{ row.caseCount }} 条生效用例 · {{ row.sceneCount }} 个场景</div>
        </template>
      </el-table-column>
      <template v-if="!compact">
        <el-table-column label="所属部门" min-width="124" show-overflow-tooltip>
          <template #default>{{ auth.activeDepartment?.name }}</template>
        </el-table-column>
        <el-table-column label="业务线" min-width="116" show-overflow-tooltip>
          <template #default>{{ line?.name }}</template>
        </el-table-column>
        <el-table-column prop="caseCount" label="生效用例" width="98" />
        <el-table-column prop="sceneCount" label="涉及场景" width="98" />
      </template>
      <el-table-column label="操作" :width="compact ? 125 : 176">
        <template #default="{ row }">
          <el-button type="primary" link @click="configuration = { serviceId: row.id }">域名与参数</el-button>
          <el-button type="primary" link @click="edit(row)">重命名</el-button>
        </template>
      </el-table-column>
    </el-table>
    <div v-if="data.total" class="pagination">
      <el-pagination v-model:current-page="page" :total="data.total" :page-size="20" :pager-count="5"
        layout="total, prev, pager, next" @current-change="load" />
    </div>
  </section>
  <AutomationEnvironmentDialog v-if="configuration" :scope="scope" :catalog="catalog" :service-id="configuration.serviceId"
    :service-mode="!!configuration.serviceId" @refresh="emit('refresh')" @close="configuration = undefined" />
  <el-dialog v-if="editor" :model-value="true" :title="editing ? '重命名服务' : '新增服务'" width="470px"
    :close-on-click-modal="false" :show-close="!saving" :before-close="close">
    <p class="scope">{{ scopeLabel }}</p>
    <el-form label-position="top" @submit.prevent="save">
      <el-form-item label="服务名称" required>
        <el-input v-model="name" maxlength="60" aria-label="服务名称" placeholder="例如，订单服务" :disabled="saving" />
      </el-form-item>
    </el-form>
    <p class="field-help">{{ editing ? '关联用例和场景将显示新名称，历史执行记录保留原名称。' : '同一业务线内的服务名称不可重复。' }}</p>
    <template #footer>
      <p v-if="issue" class="issue" role="alert">{{ issue }}</p>
      <el-button :disabled="saving" @click="close">取消</el-button>
      <el-button type="primary" :loading="saving" @click="save">保存服务</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.scope { margin: 0 0 14px; color: #63778d; }
.filters { display: grid; grid-template-columns: minmax(0, 360px) auto auto; justify-content: start; gap: 10px; padding: 0 18px 16px; }
.services :deep(.el-table .cell) { padding-inline: 12px; overflow-wrap: anywhere; }
.filters .el-button + .el-button { margin: 0; }
.issue { color: #b5342e; text-align: left; margin: 0 0 12px; }
@media (max-width: 700px) {
  .filters { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .filters .el-input { grid-column: 1 / -1; }
  .services :deep(.el-button.is-link) { margin: 0; }
}
</style>
