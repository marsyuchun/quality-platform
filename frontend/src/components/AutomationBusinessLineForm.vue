<script setup lang="ts">
import { ref } from 'vue'
import type { BusinessLine } from '../automation/model'
import { message } from '../automation/useAutomation'
import { saveBusinessLine } from '../automation/workspace'
import { ElMessage } from '../ui'

const props = defineProps<{ departmentId: string; current?: BusinessLine; cancellable: boolean }>()
const emit = defineEmits<{ saved: [line: BusinessLine]; cancel: [] }>()
const saving = defineModel<boolean>('saving', { required: true })
const name = ref(props.current?.name ?? '')
const error = ref('')
let busy = false

async function save() {
  if (busy) return
  error.value = ''
  if (!name.value.trim()) {
    error.value = '请输入业务线名称'
    return
  }
  busy = saving.value = true
  try {
    const line = await saveBusinessLine(props.departmentId, name.value, props.current)
    ElMessage.success(props.current ? '业务线已重命名' : '业务线已创建')
    emit('saved', line)
  } catch (cause) {
    error.value = message(cause)
  } finally { busy = saving.value = false }
}
</script>

<template>
  <div class="line-editor">
    <div class="line-fields">
      <el-input v-model="name" maxlength="60" aria-label="业务线名称" placeholder="业务线名称" :disabled="saving"
        @keydown.enter.prevent="save" />
      <el-button v-if="cancellable" :disabled="saving" @click="emit('cancel')">取消</el-button>
      <el-button type="primary" :loading="saving" @click="save">{{ current ? '保存名称' : '保存业务线' }}</el-button>
    </div>
    <p v-if="error" role="alert">{{ error }}</p>
  </div>
</template>

<style scoped>
.line-editor { background: #f4f7fc; border-radius: 8px; padding: 12px; }
.line-editor p { color: #b5342e; margin: 8px 0 0; }
.line-fields { display: flex; align-items: center; gap: 10px; }
.line-fields .el-input { min-width: 0; flex: 1; }
.line-fields .el-button + .el-button { margin-left: 0; }
@media (max-width: 580px) {
  .line-fields { flex-wrap: wrap; }
  .line-fields .el-input { flex: 1 0 100%; }
}
</style>
