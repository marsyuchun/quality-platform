<script setup lang="ts">
import { ref, watch } from 'vue'
import { caseRows } from './caseModel'
import { errorText, useEvaluation, type Row } from './workspace'
import EvalDrawer from './EvalDrawer.vue'

type Preview = { previewHash: string; rows: { line: number; caseId: string; status: 'new' | 'skip' | 'error'; message: string; fieldPath?: string }[] }
const emit = defineEmits<{ close: []; saved: [] }>()
const w = useEvaluation(), busy = ref(false), text = ref(''), error = ref('')
const preview = ref<Preview>(), selected = ref<number[]>([])
const status = { new: '可新增', skip: '重复跳过', error: '需修正' }
let rows: Row[] = []
watch(text, () => { preview.value = undefined; selected.value = []; error.value = '' })
async function readFile(event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0]
  if (!file || busy.value) return
  preview.value = undefined
  error.value = ''
  if (file.size > 5 * 1024 * 1024) { error.value = '文件超过 5 MB，请分批导入'; return }
  busy.value = true
  try { text.value = await file.text() }
  catch { error.value = '无法读取文件，请检查文件是否为 UTF-8 文本。' }
  finally { busy.value = false }
}
async function submit(commit = false) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    if (commit && preview.value) {
      await w.post('/cases/import', { agentId: w.agentId, mode: 'commit', rows, previewHash: preview.value.previewHash, lineNumbers: selected.value })
      emit('saved')
    } else {
      rows = caseRows(text.value)
      if (rows.length > 200) throw Error('单次最多导入 200 条用例，请分批导入')
      if (!rows.length || rows.some(r => !r || typeof r !== 'object' || Array.isArray(r))) throw Error('每条用例须为一个完整的 JSON 对象')
      preview.value = await w.post<Preview>('/cases/import', { agentId: w.agentId, mode: 'preview', rows })
      selected.value = preview.value.rows.filter(r => r.status === 'new').map(r => r.line)
    }
  } catch (e) { error.value = errorText(e) }
  finally { busy.value = false }
}
</script>

<template>
  <EvalDrawer title="导入用例" :busy="busy" :wide="true" @close="emit('close')">
    <p class="ev-help">导入到 {{ w.agent.name }}。仅导入已审核的业务资料，勿包含模拟样本、账号密钥或未脱敏数据。请先预览，确认后仅保存勾选的新增用例。</p>
    <label>选择 JSON 或 JSONL 文件<input type="file" accept=".json,.jsonl,.ndjson" :disabled="busy" @change="readFile" /></label>
    <label>用例内容<textarea v-model="text" rows="8" placeholder="粘贴单例对象、数组，或每行一条用例" :disabled="busy"></textarea></label>
    <p v-if="error" class="ev-error" role="alert">{{ error }}</p>
    <template v-if="preview">
      <div class="ev-actions"><h3>共 {{ preview.rows.length }} 条，选中 {{ selected.length }} 条</h3>
        <button class="ev-link" @click="selected = preview.rows.filter(r => r.status === 'new').map(r => r.line)">全选可新增</button>
        <button class="ev-link" @click="selected = []">清空选择</button>
      </div>
      <table class="ev-table">
        <thead><tr><th>行号</th><th>用例 ID</th><th>结果</th><th>原因或差异</th></tr></thead>
        <tbody><tr v-for="r in preview.rows" :key="r.line">
          <td><label><input v-model="selected" type="checkbox" :value="r.line" :disabled="r.status !== 'new' || busy" /> {{ r.line }}</label></td>
          <td>{{ r.caseId || '—' }}</td><td>{{ status[r.status] }}</td><td>{{ r.message }}<small v-if="r.fieldPath"> · {{ r.fieldPath }}</small></td>
        </tr></tbody>
      </table>
    </template>
    <template #footer>
      <button class="ev-button" :disabled="busy" @click="emit('close')">取消</button>
      <button :class="preview ? 'ev-button' : 'ev-primary'" :disabled="busy || !text.trim()" @click="submit()">预览导入</button>
      <button v-if="preview" class="ev-primary" :disabled="busy || !selected.length" @click="submit(true)">确认导入 {{ selected.length }} 条</button>
    </template>
  </EvalDrawer>
</template>

<style scoped>
input[type="file"] { display: block; margin-top: 8px; max-width: 100% }
textarea { font: 13px/1.55 ui-monospace, monospace }
</style>
