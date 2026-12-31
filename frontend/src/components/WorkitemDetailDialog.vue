<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { api, query, explain, type Row } from '../api/client'
import { safeRequirementUrl } from '../api/workitemLinks'
import RequirementStatusTag from './RequirementStatusTag.vue'
import { useAuth } from '../stores/auth'
import { ElMessage } from 'element-plus'
import WorkitemFields from './WorkitemFields.vue'
import WorkitemRelations from './WorkitemRelations.vue'

type Kind = 'requirement' | 'defect' | 'workitem'
type Target = { id: string; kind: Kind }
const props = defineProps<{ modelValue: boolean; itemId: string; kind: Kind }>()
const emit = defineEmits<{ 'update:modelValue': [value: boolean]; changed: [] }>()
const auth = useAuth()
const assigning = ref(false), destination = ref(''), confirmed = ref(false), saving = ref(false)
const assignmentError = ref('')
function beginAssign() {
  destination.value = detail.value?.departmentId || ''
  confirmed.value = false
  assignmentError.value = ''
  assigning.value = true
}
async function assign() {
  const item = detail.value
  if (!item || saving.value) return
  saving.value = true
  assignmentError.value = ''
  try {
    await api.put('/workitems/' + encodeURIComponent(item.id) + '/department', {
      departmentId: destination.value || null, departmentRevision: item.departmentRevision, confirmPublic: confirmed.value,
    })
    ElMessage.success('已更新工作项归属')
    emit('update:modelValue', false)
    emit('changed')
  } catch (cause) {
    assignmentError.value = explain(cause)
  } finally { saving.value = false }
}
const detail = ref<Row | null>(null), loading = ref(false), error = ref('')
const history = ref<Target[]>([]), current = ref<Target>()
let request: AbortController | undefined
const title = computed(() => (detail.value?.category === 'Req' || current.value?.kind === 'requirement') ? '需求详情'
  : (detail.value?.category === 'Bug' || current.value?.kind === 'defect') ? '缺陷详情' : '任务详情')
const tasks = computed(() => (detail.value?.related || []).filter((row: Row) => row.category === 'Task'))
const defects = computed(() => (detail.value?.related || []).filter((row: Row) => row.category === 'Bug'))
const isRequirement = computed(() => detail.value?.category === 'Req' || current.value?.kind === 'requirement')
const sourceRequirementUrl = computed(() => safeRequirementUrl(detail.value?.sourceRequirementUrl))

async function load(target: Target) {
  request?.abort()
  const controller = new AbortController()
  request = controller
  assigning.value = false
  current.value = target
  detail.value = null
  loading.value = true
  error.value = ''
  const resource = ({ requirement: 'requirements', defect: 'defects', workitem: 'workitems' })[target.kind]
  try {
    const { data } = await query<Row>(`/${resource}/${encodeURIComponent(target.id)}`, { departmentId: auth.activeDepartment?.id }, { signal: controller.signal })
    if (!controller.signal.aborted) detail.value = data
  } catch (cause) {
    if (!controller.signal.aborted) error.value = explain(cause)
  } finally { if (!controller.signal.aborted) loading.value = false }
}
function openRelated(row: Row, kind: Kind) {
  if (current.value) history.value.push(current.value)
  return load({ id: row.id, kind })
}
function back() {
  const previous = history.value.pop()
  if (previous) return load(previous)
}
watch(() => [props.modelValue, props.itemId, props.kind] as const, ([visible, id, kind]) => {
  request?.abort()
  if (!visible || !id) return
  history.value = []
  void load({ id, kind })
}, { immediate: true })
onUnmounted(() => request?.abort())
</script>

<template>
  <el-dialog :model-value="modelValue" :title="title" width="1080px" destroy-on-close top="5vh" @update:model-value="emit('update:modelValue', $event)">
    <div class="detail-toolbar"><el-button v-if="history.length" size="small" @click="back">返回上一项</el-button><span class="muted">来源字段只读</span></div>
    <div v-if="loading" class="detail-loading" role="status">正在读取详情…</div>
    <div v-else-if="error" class="detail-error" role="alert"><span>详情读取失败，{{ error }}</span><el-button v-if="current" @click="load(current)">重试</el-button></div>
    <template v-else-if="detail">
      <div class="ownership">
        <span>所属部门　{{ detail.departmentName || '未绑定 · 所有登录用户可见' }}</span>
        <router-link v-if="detail.category === 'Task'" :to="{ path: '/requirements/follow', query: { taskId: detail.id } }"
          class="source-link" target="_blank" rel="noopener">任务链接</router-link>
        <el-button v-if="auth.user?.adminFlag && !assigning" link type="primary" @click="beginAssign">设置归属</el-button>
        <template v-if="assigning">
          <el-select v-model="destination" aria-label="工作项所属部门" :disabled="saving" style="width: 225px" @change="confirmed = false">
            <el-option label="未绑定 · 所有登录用户可见" value="" />
            <el-option v-for="d in auth.departments" :key="d.id" :value="d.id" :label="d.name" />
          </el-select>
          <el-checkbox v-if="!destination && detail.departmentId" v-model="confirmed">确认解除绑定，所有登录用户都将看到这条记录</el-checkbox>
          <el-button :disabled="saving" @click="assigning = false">取消</el-button>
          <el-button type="primary" :loading="saving" :disabled="destination === (detail.departmentId || '') || (!destination && !confirmed)" @click="assign">保存</el-button>
          <span v-if="detail.category === 'Task' && destination && destination !== detail.departmentId" class="muted">
            请保存任务链接。调整后如果看不到原需求，可在目标部门通过链接打开任务。
          </span>
          <span v-if="assignmentError" class="detail-error" role="alert">{{ assignmentError }}</span>
        </template>
      </div>
      <div class="requirement-heading"><span class="eyebrow">{{ detail.serialNumber || detail.externalId }}</span><h2>{{ detail.subject }}</h2><p class="muted">{{ detail.projectName }} · {{ detail.ownerName || '未分配' }} · <RequirementStatusTag :status="detail.sourceStatus" /></p><a v-if="isRequirement && sourceRequirementUrl" :href="sourceRequirementUrl" target="_blank" rel="noopener noreferrer" class="source-link">在云效查看需求</a></div>
      <el-alert v-if="isRequirement && detail.relationsStale" title="最近一次关联同步失败，下方为最后一次成功保存的关联记录。" type="warning" :closable="false" />
      <template v-if="isRequirement">
        <WorkitemRelations title="关联任务（含子项）" :items="tasks" empty-text="暂无关联任务，或目标不在当前可见范围内" @open="openRelated($event, 'workitem')" />
        <WorkitemRelations title="关联缺陷" :items="defects" empty-text="暂无关联缺陷，或目标不在当前可见范围内" @open="openRelated($event, 'workitem')" />
        <p v-if="detail.hasUnavailableRelations" class="muted">部分历史关联暂不可用。</p>
      </template>
      <WorkitemRelations v-else title="关联需求" :items="detail.requirements || []" empty-text="暂无关联需求，或需求不在当前可见范围内" @open="openRelated($event, 'requirement')" />
      <WorkitemFields :item="detail" />
    </template>
    <template #footer><el-button @click="emit('update:modelValue', false)">关闭</el-button></template>
  </el-dialog>
</template>

<style scoped>
.ownership { display:flex; flex-wrap:wrap; gap:12px; align-items:center; background:#f3f7ff; border-radius:9px; padding:12px 14px; margin:12px 0; }
.detail-toolbar { display: flex; justify-content: space-between; gap: 12px; margin-bottom: 16px; }
.detail-toolbar .muted { margin-left: auto; font-size: 12px; }
.detail-loading { padding: 50px 0; text-align: center; color: var(--el-text-color-secondary); }
.detail-error { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; padding: 24px 0; color: var(--el-color-danger); }
.requirement-heading h2 { white-space: pre-wrap; overflow-wrap: anywhere; }
.source-link { display: inline-block; margin-bottom: 12px; color: var(--el-color-primary); text-decoration: none; }
.source-link:hover { text-decoration: underline; }
</style>
