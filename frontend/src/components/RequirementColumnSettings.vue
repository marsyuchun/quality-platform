<script setup lang="ts">
import { useAuth } from '../stores/auth'
import { computed, ref } from 'vue'
import { api, explain, isNotFound } from '../api/client'
import type { RequirementColumn } from '../api/requirementFields'

const auth = useAuth()
const props = withDefaults(defineProps<{ columns: RequirementColumn[]; projectId: string; projectName: string; view?: 'all' | 'follow' }>(), { view: 'all' })
const emit = defineEmits<{ close: []; saved: []; unavailable: [projectId: string] }>()
const selected = ref(props.columns.filter(column => column.fixed || column.visible))
const selectedKeys = computed(() => new Set(selected.value.map(column => column.key)))
const choices = computed(() => [...selected.value, ...props.columns.filter(column => !selectedKeys.value.has(column.key))])
const saving = ref(false), error = ref('')
const dragging = ref(''), dropIndex = ref(-1)

function toggle(column: RequirementColumn, index: number, visible: boolean) {
  if (visible) selected.value.push(column)
  else selected.value.splice(index, 1)
}
function endDrag() {
  dragging.value = ''
  dropIndex.value = -1
}
function startDrag(event: DragEvent, column: RequirementColumn) {
  if (saving.value || !event.dataTransfer) return
  dragging.value = column.key
  event.dataTransfer.effectAllowed = 'move'
  event.dataTransfer.setData('text/plain', column.key)
}
function dragOver(event: DragEvent, index: number) {
  if (!dragging.value || saving.value || index >= selected.value.length) {
    dropIndex.value = -1
    return
  }
  event.preventDefault()
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'move'
  const bounds = (event.currentTarget as HTMLElement).getBoundingClientRect()
  dropIndex.value = event.clientY < bounds.y + bounds.height / 2 ? index : index + 1
}
function drop(event: DragEvent) {
  if (!dragging.value || saving.value || dropIndex.value < 0) return
  event.preventDefault()
  const from = selected.value.findIndex(column => column.key === dragging.value)
  if (from >= 0) {
    const target = dropIndex.value - (from < dropIndex.value ? 1 : 0)
    const [column] = selected.value.splice(from, 1)
    selected.value.splice(target, 0, column)
  }
  endDrag()
}
function moveWithKey(event: KeyboardEvent, index: number) {
  const offset = event.key === 'ArrowUp' ? -1 : event.key === 'ArrowDown' ? 1 : 0
  if (!offset || saving.value) return
  event.preventDefault()
  const target = index + offset
  if (target < 0 || target >= selected.value.length) return
  const [column] = selected.value.splice(index, 1)
  selected.value.splice(target, 0, column)
}
function scrollDrag(event: DragEvent) {
  if (!dragging.value) return
  const list = event.currentTarget as HTMLElement
  const bounds = list.getBoundingClientRect()
  if (event.clientY < bounds.top + 28) list.scrollTop -= 12
  if (event.clientY > bounds.bottom - 28) list.scrollTop += 12
}
async function save(visibleKeys: string[] | null) {
  if (saving.value) return
  saving.value = true
  error.value = ''
  try {
    await api.put('/requirements/columns', { visibleKeys }, { params: { departmentId: auth.activeDepartment?.id, projectId: props.projectId, view: props.view } })
    emit('saved')
  } catch (e) {
    if (props.projectId && isNotFound(e)) emit('unavailable', props.projectId)
    else error.value = explain(e)
  } finally { saving.value = false }
}
</script>

<template>
  <el-dialog :model-value="true" title="列设置" width="480px" :show-close="!saving"
    :close-on-click-modal="!saving" :close-on-press-escape="!saving" @update:model-value="!$event && emit('close')">
    <div class="column-summary">
      <p class="dialog-subtitle">设置仅应用于当前账号的「{{ projectName }}」列表。</p>
      <span class="column-count" role="status">已显示 {{ selected.length }} 列</span>
    </div>
    <p class="sort-help">拖动已选字段调整顺序，固定字段始终展示。</p>
    <el-alert v-if="error" :title="error" type="error" :closable="false" />
    <ul class="column-choices" aria-label="需求列表显示列及顺序" @dragover="scrollDrag">
      <li v-for="(column, index) in choices" :key="column.key" :data-column="column.key"
        :class="{ dragging: dragging === column.key, 'drop-before': dropIndex === index,
          'drop-after': index === selected.length - 1 && dropIndex === selected.length }"
        @dragover="dragOver($event, index)" @drop="drop">
        <button v-if="index < selected.length" type="button" class="drag-handle" :draggable="!saving" :disabled="saving"
          :aria-label="'拖拽' + column.label + '排序'" title="拖拽调整顺序，方向键微调"
          @dragstart="startDrag($event, column)" @dragend="endDrag" @keydown="moveWithKey($event, index)">
          <span aria-hidden="true">⠿</span>
        </button>
        <span v-else class="drag-placeholder" aria-hidden="true"></span>
        <el-checkbox :model-value="index < selected.length" :disabled="column.fixed || saving"
          @change="toggle(column, index, $event === true)">{{ column.label }}</el-checkbox>
        <span v-if="column.fixed" class="fixed-label">固定显示</span>
      </li>
    </ul>
    <template #footer>
      <div class="column-footer">
        <el-button :disabled="saving" @click="save(null)">恢复默认</el-button>
        <el-button :disabled="saving" @click="emit('close')">取消</el-button>
        <el-button type="primary" :loading="saving" @click="save(selected.map(column => column.key))">保存</el-button>
      </div>
    </template>
  </el-dialog>
</template>

<style scoped>
.column-summary { display: flex; align-items: baseline; flex-wrap: wrap; justify-content: space-between; gap: 6px 12px; margin-bottom: 12px; }
.column-summary .dialog-subtitle { margin: 0; }
.column-count { color: #63778d; font-size: 12px; }
.sort-help { margin: 0 0 8px; color: #63778d; font-size: 12px; }
.column-choices { list-style: none; margin: 0; padding: 0; max-height: 48vh; overflow-y: auto; }
.column-choices li { position: relative; display: flex; align-items: center; gap: 10px; padding: 4px 8px; border-bottom: 1px solid #edf1f5; }
.column-choices .el-checkbox { flex: 1; min-width: 0; height: auto; min-height: 32px; margin: 0; white-space: normal; }
.drag-handle, .drag-placeholder { flex: 0 0 24px; width: 24px; }
.drag-handle { border: 0; padding: 4px 0; border-radius: 4px; background: transparent; color: #7a8794; font-size: 24px; line-height: 24px; cursor: grab; }
.drag-handle:hover, .drag-handle:focus-visible { color: var(--el-color-primary); background: var(--el-color-primary-light-9); }
.drag-handle:active { cursor: grabbing; }
.dragging { opacity: .4; }
.drop-before::before, .drop-after::after { content: ''; position: absolute; left: 8px; right: 8px; height: 2px; background: var(--el-color-primary); pointer-events: none; }
.drop-before::before { top: 0; }
.drop-after::after { bottom: 0; }
.column-choices :deep(.el-checkbox__label) { overflow-wrap: anywhere; }
.column-choices :deep(.is-disabled .el-checkbox__label) { color: #63778d; }
.fixed-label { flex-shrink: 0; color: #63778d; font-size: 12px; }
.column-footer { display: flex; align-items: center; gap: 8px; }
.column-footer .el-button { margin-left: 0; }
.column-footer .el-button:first-child { margin-right: auto; }
</style>
