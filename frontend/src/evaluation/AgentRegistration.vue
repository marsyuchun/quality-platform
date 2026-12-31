<script setup lang="ts">
import { onScopeDispose, reactive, ref } from 'vue'
import { useAuth } from '../stores/auth'
import EvalDrawer from './EvalDrawer.vue'
import { accessModes, errorText, evaluationClient, registration, type Agent } from './workspace'

const auth = useAuth()
const emit = defineEmits<{ close: []; created: [value: Agent] }>()
const form = reactive({
  departmentId: auth.activeDepartment?.id || '', name: '', agentKey: '',
  versionNo: '', accessMode: 'http', responseMode: 'json',
})
const error = ref(''), busy = ref(false)
const controller = new AbortController()
onScopeDispose(() => controller.abort())
async function save() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    const payload = registration(form, auth.departments.map(d => d.id))
    const agent = await evaluationClient(payload.departmentId, controller.signal).post<Agent>('/agents', payload)
    if (!controller.signal.aborted) emit('created', agent)
  } catch (e) { error.value = errorText(e) }
  finally { busy.value = false }
}
</script>

<template>
  <EvalDrawer title="新增智能体" :busy="busy" @close="emit('close')">
    <h3>归属范围</h3>
    <label>所属部门
      <select v-model="form.departmentId" :disabled="busy">
        <option v-for="d in auth.departments" :key="d.id" :value="d.id">{{ d.name }}</option>
      </select>
    </label>
    <h3>智能体档案</h3>
    <div class="ev-grid">
      <label>智能体名称<input v-model="form.name" maxlength="120" placeholder="输入业务名称" /></label>
      <label>稳定标识<input v-model="form.agentKey" maxlength="80" placeholder="小写字母开头，部门内唯一" /></label>
      <label class="ev-full">当前版本号（选填）<input v-model="form.versionNo" maxlength="64" placeholder="在线执行前需维护版本号" /></label>
      <label>接入方式<select v-model="form.accessMode">
        <option v-for="(name, code) in accessModes" :key="code" :value="code">{{ name }}</option>
      </select></label>
      <label v-if="form.accessMode === 'http'">响应格式<select v-model="form.responseMode">
        <option value="json">JSON 整包</option><option value="sse">SSE 事件流</option><option value="">稍后配置</option>
      </select></label>
    </div>
    <p class="ev-help">创建后会生成环境草稿。请在「环境与取证」补齐连接信息。同部门成员均可维护和使用该智能体。</p>
    <p v-if="error" class="ev-error" role="alert">{{ error }}</p>
    <template #footer>
      <button class="ev-button" :disabled="busy" @click="emit('close')">取消</button>
      <button class="ev-primary" :disabled="busy || !form.departmentId" @click="save">{{ busy ? '保存中…' : '保存智能体' }}</button>
    </template>
  </EvalDrawer>
</template>
