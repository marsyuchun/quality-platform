<script setup lang="ts">
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api, explain } from '../api/client'
import DepartmentSelect from './DepartmentSelect.vue'

const props = defineProps<{
  resource: 'roles' | 'departments'
  id: string
  name: string
  parentId?: string | null
}>()
const emit = defineEmits<{ close: []; saved: [name: string] }>()
const label = props.resource === 'roles' ? '角色' : '部门'
const title = (props.id ? '编辑' : '新增') + label
const name = ref(props.name)
const parentId = ref(props.parentId ?? '')
const saving = ref(false)
const error = ref('')

async function save() {
  if (saving.value) return
  const value = name.value.trim()
  if (!value) {
    error.value = '请输入' + label + '名称'
    return
  }
  saving.value = true
  error.value = ''
  try {
    const url = '/' + props.resource
    const body = props.resource === 'departments'
      ? { name: value, parentId: parentId.value || null }
      : { name: value }
    const { data } = props.id
      ? await api.put(url + '/' + encodeURIComponent(props.id), body)
      : await api.post(url, body)
    ElMessage.success(label + '已保存')
    emit('saved', data.name)
  } catch (cause) {
    error.value = explain(cause)
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <el-dialog :model-value="true" :title="title" width="min(92vw, 29rem)" :show-close="!saving"
    :close-on-click-modal="false" :close-on-press-escape="!saving" @update:model-value="!$event && emit('close')">
    <el-form label-position="top" @submit.prevent="save">
      <el-form-item :label="label + '名称'" required :error="error">
        <el-input v-model="name" :aria-label="label + '名称'" maxlength="40" show-word-limit
          :disabled="saving" @input="error = ''" />
      </el-form-item>
      <el-form-item v-if="resource === 'departments' && parentId" label="上级部门" required>
        <DepartmentSelect v-model="parentId" aria-label="上级部门" :exclude-id="id"
          :disabled="saving" @update:model-value="error = ''" />
        <p v-if="id" class="field-help">更换上级部门时，下级部门会一同移动。</p>
      </el-form-item>
      <p v-else-if="resource === 'departments'" class="field-help">总部是组织根节点，无上级部门。</p>
    </el-form>
    <template #footer>
      <el-button :disabled="saving" @click="emit('close')">取消</el-button>
      <el-button type="primary" :loading="saving" @click="save">保存</el-button>
    </template>
  </el-dialog>
</template>
