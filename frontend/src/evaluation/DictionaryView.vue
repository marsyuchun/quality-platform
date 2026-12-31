<script setup lang="ts">
import { onScopeDispose, ref, watch } from 'vue'
import { api } from '../api/client'
import { ElMessage } from '../ui'
import EvalDrawer from './EvalDrawer.vue'
import { dictionary, dictionaryChanges, dictTypes, errorText, writeHeaders, type DictEntry } from './workspace'

const kind = ref('执行方式'), rows = ref<DictEntry[]>([]), editing = ref<DictEntry>()
const loading = ref(false), saving = ref(false), error = ref(''), message = ref(''), attempt = ref(0)
const lifetime = new AbortController()
onScopeDispose(() => lifetime.abort())
watch([kind, attempt], async ([type], _previous, cleanup) => {
  const request = new AbortController()
  cleanup(() => request.abort())
  loading.value = true
  rows.value = []
  error.value = ''
  try {
    const result = await dictionary(type, request.signal, true)
    if (!request.signal.aborted) rows.value = result
  } catch (e) { if (!request.signal.aborted) error.value = errorText(e) }
  finally { if (!request.signal.aborted) loading.value = false }
}, { immediate: true })
async function save() {
  const item = editing.value
  if (!item || saving.value) return
  saving.value = true
  try {
    await api.put('/dictionary-items/' + item.id, dictionaryChanges(item, rows.value), { headers: writeHeaders(), signal: lifetime.signal })
    ElMessage.success('字典项已更新')
    editing.value = undefined
    attempt.value++
  } catch (e) { message.value = errorText(e) }
  finally { saving.value = false }
}
</script>

<template>
  <section class="ev-workspace">
    <header class="ev-heading"><div><h1>字典管理</h1><p>维护平台共用的显示名称、启用状态与排序。</p></div></header>
    <div class="ev-tabs"><button v-for="d in dictTypes" :key="d" :class="{ active: kind === d }" @click="kind = d">{{ d }}</button></div>
    <section class="ev-panel ev-stack">
      <p v-if="kind === '执行方式'" class="ev-help">停用后不能用于新计划、冻结或派发。历史记录保留原名称。</p>
      <p v-else-if="kind === '测试身份'" class="ev-help">测试身份类型只读。请在评测中心的「数据与身份」配置账号和具体授权。</p>
      <p v-else class="ev-help">中文名称用于用例检查项、评估器和评分卡。改名不会更改规则、权重或历史记录。</p>
      <p v-if="error" class="ev-error">{{ error }}　<button class="ev-link" @click="attempt++">重试</button></p>
      <p v-else-if="loading" class="ev-empty">正在加载字典…</p>
      <table v-else class="ev-table">
        <thead><tr><th>显示名称</th><th>固定编码</th><th>排序</th><th>状态</th><th>操作</th></tr></thead>
        <tbody><tr v-for="row in rows" :key="row.id">
          <td>{{ row.label }}</td><td>{{ row.code }}</td><td>{{ row.sortOrder }}</td>
          <td><span :class="['ev-tag', row.enabled ? 'ok' : 'draft']">{{ row.enabled ? '启用' : '停用' }}</span></td>
          <td><small v-if="row.type === '测试身份'">只读</small>
            <button v-else class="ev-link" @click="editing = { ...row }; message = ''">编辑</button>
          </td>
        </tr></tbody>
      </table>
    </section>
    <EvalDrawer v-if="editing" :title="'编辑' + kind" :busy="saving" @close="editing = undefined">
      <p>固定编码　{{ editing.code }}</p>
      <label>显示名称<input v-model="editing.label" maxlength="40" /></label>
      <label>排序<input v-model.number="editing.sortOrder" type="number" min="0" max="999" /></label>
      <label v-if="kind === '执行方式'"><input v-model="editing.enabled" type="checkbox" /> 启用</label>
      <p v-if="message" class="ev-error" role="alert">{{ message }}</p>
      <template #footer>
        <button class="ev-button" :disabled="saving" @click="editing = undefined">取消</button>
        <button class="ev-primary" :disabled="saving" @click="save">保存字典项</button>
      </template>
    </EvalDrawer>
  </section>
</template>
