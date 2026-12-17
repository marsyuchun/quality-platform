<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { api, explain, type Row } from '../api/client'
import { safeRequirementUrl } from '../api/workitemLinks'
import RequirementStatusTag from './RequirementStatusTag.vue'
import UnavailableWorkitemRelations from './UnavailableWorkitemRelations.vue'
import WorkitemFields from './WorkitemFields.vue'
import WorkitemRelations from './WorkitemRelations.vue'

type Kind = 'requirement' | 'defect' | 'workitem'
type Target = { id: string; kind: Kind }
const props = defineProps<{ modelValue: boolean; itemId: string; kind: Kind }>()
const emit = defineEmits<{ 'update:modelValue': [value: boolean] }>()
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
  const query = new AbortController()
  request = query
  current.value = target
  detail.value = null
  loading.value = true
  error.value = ''
  const resource = ({ requirement: 'requirements', defect: 'defects', workitem: 'workitems' })[target.kind]
  try {
    const { data } = await api.get<Row>(`/${resource}/${encodeURIComponent(target.id)}`, { signal: query.signal })
    if (!query.signal.aborted) detail.value = data
  } catch (cause) {
    if (!query.signal.aborted) error.value = explain(cause)
  } finally { if (!query.signal.aborted) loading.value = false }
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
    <div class="detail-toolbar"><el-button v-if="history.length" size="small" @click="back">返回上一项</el-button><span class="muted">同步数据只读</span></div>
    <div v-if="loading" class="detail-loading" role="status">正在读取详情…</div>
    <div v-else-if="error" class="detail-error" role="alert"><span>详情读取失败，{{ error }}</span><el-button v-if="current" @click="load(current)">重试</el-button></div>
    <template v-else-if="detail">
      <div class="requirement-heading"><span class="eyebrow">{{ detail.serialNumber || detail.externalId }}</span><h2>{{ detail.subject }}</h2><p class="muted">{{ detail.projectName }} · {{ detail.ownerName || '未分配' }} · <RequirementStatusTag :status="detail.sourceStatus" /></p><a v-if="isRequirement && sourceRequirementUrl" :href="sourceRequirementUrl" target="_blank" rel="noopener noreferrer" class="source-link">在云效查看需求</a></div>
      <el-alert v-if="isRequirement && detail.relationsStale" title="最近一次关联同步失败，下方为最后一次成功保存的关联记录。" type="warning" :closable="false" />
      <template v-if="isRequirement">
        <WorkitemRelations title="关联任务（含子项）" :items="tasks" empty-text="暂无关联任务，或目标不在当前账号的授权项目范围内" @open="openRelated($event, 'workitem')" />
        <WorkitemRelations title="关联缺陷" :items="defects" empty-text="暂无关联缺陷，或目标不在当前账号的授权项目范围内" @open="openRelated($event, 'workitem')" />
        <UnavailableWorkitemRelations v-if="detail.unavailableRelations?.length" :items="detail.unavailableRelations" />
      </template>
      <WorkitemRelations v-else title="关联需求" :items="detail.requirements || []" empty-text="暂无关联需求，或需求不在当前账号的授权项目范围内" @open="openRelated($event, 'requirement')" />
      <WorkitemFields :item="detail" />
    </template>
    <template #footer><el-button @click="emit('update:modelValue', false)">关闭</el-button></template>
  </el-dialog>
</template>

<style scoped>
.detail-toolbar { display: flex; justify-content: space-between; gap: 12px; margin-bottom: 16px; }
.detail-toolbar .muted { margin-left: auto; font-size: 12px; }
.detail-loading { padding: 50px 0; text-align: center; color: var(--el-text-color-secondary); }
.detail-error { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; padding: 24px 0; color: var(--el-color-danger); }
.requirement-heading h2 { white-space: pre-wrap; overflow-wrap: anywhere; }
.source-link { display: inline-block; margin-bottom: 12px; color: var(--el-color-primary); text-decoration: none; }
.source-link:hover { text-decoration: underline; }
</style>
