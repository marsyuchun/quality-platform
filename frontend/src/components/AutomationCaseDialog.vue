<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import type { Catalog, CaseRow, CaseVersion, Environment, Scope, Service } from '../automation/model'
import { confirmDiscard, saveDraft, stageTitles, useScopeLabel } from '../automation/cases'
import { methods, parameterNames, parameterValues, resolveRequest, type ApiCase } from '../automation/runner'
import { message } from '../automation/useAutomation'
import { ElMessage } from '../ui'
import AutomationEnvironmentDialog from './AutomationEnvironmentDialog.vue'

const props = defineProps<{
  scope: Scope; catalog: Catalog; services: Service[]; row?: CaseRow; preview: boolean
}>()
const emit = defineEmits<{ close: []; saved: []; refresh: [] }>()
const label = useScopeLabel(props)
const active = props.row?.activeVersion, pending = props.row?.pendingVersion
const versions = [active, pending].filter((item): item is CaseVersion => !!item)
const initial = props.preview ? versions[0] : pending || active
const versionNo = ref(initial?.versionNo)
const number = pending?.versionNo ?? (active?.versionNo || 0) + 1
const title = props.preview ? '用例参数预览' :
  (!props.row ? '新增用例' : pending ? '修订草稿' : '新建版本') + ' · V' + number
const reason = pending?.stage === 'REJECTED' ? pending.reviewLog.slice().reverse().find(entry => entry.action === 'REJECTED')?.comment : ''
const name = ref(props.row?.name || '')
const serviceId = ref(initial?.serviceId || props.services[0]?.id || '')
const service = computed(() => props.services.find(item => item.id === serviceId.value))
const method = ref<ApiCase['method']>(initial?.template.method || 'GET')
const path = ref(initial?.template.path || '')
const body = ref(initial?.template.body || '')
const hasBody = computed(() => method.value !== 'GET' && method.value !== 'DELETE')
const expected = ref(initial?.template.expectedStatus ?? 200)
const defaults = shallowRef<Record<string, string>>(initial?.template.defaults || {})
const newKey = ref(''), position = ref<'query' | 'path' | 'json'>('query')
const error = ref(''), saving = ref(false)
const configuring = ref(false)
const environmentId = ref(props.catalog.environments[0]?.id || '')
const recentlySaved = shallowRef<Environment>()
const environment = computed(() => {
  const env = props.catalog.environments.find(item => item.id === environmentId.value)
  const saved = recentlySaved.value
  return saved && saved.id === environmentId.value && (!env || saved.revision > env.revision) ? saved : env
})
watch(() => props.catalog.environments, envs => {
  recentlySaved.value = undefined
  if (!envs.some(item => item.id === environmentId.value)) environmentId.value = envs[0]?.id || ''
})
function environmentSaved(env: Environment, updatedService: string) {
  recentlySaved.value = env
  if (!updatedService || updatedService === serviceId.value) environmentId.value = env.id
}
function chooseVersion(n: number) {
  const version = versions.find(item => item.versionNo === n)
  if (!version) return
  versionNo.value = n
  serviceId.value = version.serviceId
  const template = version.template
  path.value = template.path
  method.value = template.method
  body.value = template.body
  expected.value = template.expectedStatus
  defaults.value = template.defaults || {}
}
watch(hasBody, allowed => { if (!allowed && position.value === 'json') position.value = 'query' })
const form = computed(() => JSON.stringify([name.value, serviceId.value, method.value, path.value, body.value, expected.value, defaults.value]))
const original = form.value
async function close() {
  if (!saving.value && await confirmDiscard(!props.preview && original !== form.value)) emit('close')
}

const template = computed<ApiCase>(() => ({
  name: name.value.trim() || '未命名用例', method: method.value, path: path.value.trim(),
  expectedStatus: expected.value, body: hasBody.value ? body.value.trim() : '',
}))
const references = computed(() => {
  try {
    const names = parameterNames(template.value)
    const [route, ...query] = template.value.path.split('?')
    const strings = Array.from(template.value.body.matchAll(/"(?:\\.|[^"\\])*"/g), token => JSON.parse(token[0]) as string)
    return { fields: names.map(key => {
      const token = '{{' + key + '}}'
      const places = [route.includes(token) && '路径', query.join('?').includes(token) && 'Query',
        strings.some(value => value.includes(token)) && 'JSON']
      return { key, place: places.filter(Boolean).join('、') }
    }) }
  } catch (cause) {
    return { fields: [], issue: path.value.trim() ? message(cause) : '填写相对路径后即可预览请求。' }
  }
})
const draft = computed<ApiCase>(() => {
  const keys = new Set(references.value.fields.map(field => field.key))
  const used = Object.entries(defaults.value).filter(([key, value]) => keys.has(key) && value.trim())
  return { ...template.value, defaults: Object.fromEntries(used) }
})
function updateDefault(key: string, value: string) {
  defaults.value = { ...defaults.value, [key]: value }
}
const resolution = computed(() => {
  let config: ReturnType<typeof parameterValues> | undefined
  try {
    if (references.value.issue) return { issue: references.value.issue }
    if (!environment.value) return { issue: '尚未配置环境，可先保存草稿。' }
    if (!service.value) return { issue: '请选择当前业务线的服务。' }
    config = parameterValues(draft.value, environment.value, serviceId.value)
    const request = resolveRequest(draft.value, environment.value, serviceId.value)
    return { config, request }
  } catch (cause) { return { config, issue: message(cause) } }
})
function appendReference() {
  const key = newKey.value.trim()
  error.value = ''
  if (!/^[A-Za-z_][A-Za-z0-9_]{0,63}$/.test(key)) {
    error.value = '参数名须以字母或下划线开头，限 64 个英文字母、数字或下划线。'
    return
  }
  const token = '{{' + key + '}}'
  if (position.value === 'json') {
    const source = body.value.trim() || '{}'
    let parsed
    try { parsed = JSON.parse(source) } catch { error.value = '请先检查 JSON 请求体格式'; return }
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      error.value = '请在 JSON 字符串值中直接引用 ' + token
      return
    }
    if (Object.hasOwn(parsed, key)) { error.value = '已存在同名 JSON 字段'; return }
    // Preserve long numeric IDs by appending to the original JSON text.
    const next = source.slice(0, -1).trimEnd() + (Object.keys(parsed).length ? ', ' : '') + '"' + key + '":"' + token + '"}'
    if (next.length > 4096) { error.value = '请求体不能超过 4096 个字符'; return }
    body.value = next
  } else {
    const [route, ...tail] = (path.value.trim() || '/').split('?')
    const query = tail.join('?')
    if (position.value === 'query' && new URLSearchParams(query).has(key)) { error.value = '已存在同名 Query 参数'; return }
    const next = position.value === 'path' ? route.replace(/\/$/, '') + '/' + token + (query ? '?' + query : '')
      : route + '?' + (query ? query + '&' : '') + key + '=' + token
    if (next.length > 500) { error.value = '相对路径与查询串合计不能超过 500 个字符'; return }
    path.value = next
  }
  newKey.value = ''
}
async function save() {
  if (props.preview || saving.value) return
  saving.value = true
  error.value = ''
  try {
    if (!name.value.trim()) throw new Error('请填写用例名称')
    if (!service.value) throw new Error('请选择平台服务')
    await saveDraft(props.scope, service.value.id, draft.value, props.row)
    ElMessage.success('草稿已保存，可提交评审')
    emit('saved')
  } catch (cause) { error.value = message(cause) }
  finally { saving.value = false }
}
</script>

<template>
  <el-dialog :model-value="true" :title="title" width="min(820px, 96vw)" :show-close="!saving"
    :close-on-click-modal="false" :close-on-press-escape="!saving" :before-close="close">
    <div class="top">
      <div>
        <h2 v-if="preview">{{ name }}</h2>
        <span class="field-help">{{ label }}</span>
      </div>
      <el-select v-if="preview" :model-value="versionNo" aria-label="预览版本" @change="chooseVersion">
        <el-option v-for="version in versions" :key="version.versionNo" :value="version.versionNo"
          :label="'V' + version.versionNo + ' · ' + stageTitles[version.stage]" />
      </el-select>
    </div>
    <section v-if="preview" class="snapshot">
      <strong>{{ service?.name }} · 预期 HTTP {{ expected }}</strong>
      <code>{{ method }} {{ path }}</code>
      <code v-if="body">{{ body }}</code>
    </section>
    <el-form v-else label-position="top" :disabled="saving" @submit.prevent>
      <el-alert v-if="reason" type="warning" :title="'上次驳回原因 · ' + reason" :closable="false" />
      <div class="grid">
        <el-form-item label="用例名称" required>
          <el-input v-model="name" :readonly="!!row" aria-label="用例名称" maxlength="80" placeholder="例如，查看订单详情" />
        </el-form-item>
        <el-form-item label="平台服务" required>
          <el-select v-model="serviceId" aria-label="平台服务" filterable placeholder="选择当前业务线的服务">
            <el-option v-for="item in services" :key="item.id" :label="item.name" :value="item.id" />
          </el-select>
        </el-form-item>
      </div>
      <div class="grid request">
        <el-form-item label="请求方法" required>
          <el-select v-model="method" aria-label="请求方法">
            <el-option v-for="verb in methods" :key="verb" :label="verb" :value="verb" />
          </el-select>
        </el-form-item>
        <el-form-item label="相对路径" required class="path">
          <el-input v-model="path" aria-label="相对路径" maxlength="500" placeholder="/orders/{{orderId}}" />
        </el-form-item>
        <el-form-item label="预期状态码" required>
          <el-input-number v-model="expected" aria-label="预期状态码" :min="200" :max="599" :controls="false" />
        </el-form-item>
      </div>
      <el-form-item v-if="hasBody" label="JSON 请求体（选填）">
        <el-input v-model="body" type="textarea" :autosize="{ minRows: 2, maxRows: 6 }" maxlength="4096"
          placeholder='{"orderId":"{{orderId}}"}' />
      </el-form-item>
      <p class="field-help">用 <code v-pre>{{参数名}}</code> 引用参数或在下方添加，删除模板中的引用即可移除。</p>
    </el-form>
    <section class="parameters">
      <div class="heading">
        <h2>请求参数 <small>{{ references.fields.length }} 项</small></h2>
        <div class="controls">
          <span>预览环境</span>
          <el-select v-model="environmentId" aria-label="预览环境" :disabled="saving || !catalog.environments.length" placeholder="暂无环境">
            <el-option v-for="env in catalog.environments" :key="env.id" :value="env.id" :label="env.name" />
          </el-select>
          <el-button type="primary" link :disabled="saving || !service" @click="configuring = true">域名与参数</el-button>
        </div>
      </div>
      <div v-if="references.fields.length" class="param-row titles">
        <span>名称 / 位置</span><span>用例默认值</span><span>实际值</span><span>取值来源</span>
      </div>
      <div v-for="field in references.fields" :key="field.key" class="param-row">
        <div><code>{{ field.key }}</code><small>{{ field.place }}</small></div>
        <div data-label="用例默认值">
          <code v-if="preview">{{ draft.defaults?.[field.key] && Object.hasOwn(draft.defaults, field.key) ? draft.defaults[field.key] : '—' }}</code>
          <el-input v-else :model-value="Object.hasOwn(defaults, field.key) ? defaults[field.key] : ''" :disabled="saving"
            maxlength="500" :aria-label="field.key + ' 默认值'" placeholder="选填" @update:model-value="updateDefault(field.key, $event)" />
        </div>
        <div data-label="实际值"><code>{{ resolution.config?.values[field.key] ?? '—' }}</code></div>
        <div><span class="source" :data-source="resolution.config?.sources[field.key]">{{ resolution.config?.sources[field.key] ?? '未配置' }}</span></div>
      </div>
      <div class="output">
        <template v-if="resolution.request">
          <div class="top">
            <strong>请求预览</strong>
            <small>{{ service?.name }} · {{ environment?.serviceConfigs[serviceId]?.baseUrl ? '服务专属' : '环境公共' }}地址</small>
          </div>
          <code><b>{{ method }}</b> {{ resolution.request.url }}</code>
          <code v-if="resolution.request.body">{{ resolution.request.body }}</code>
        </template>
        <p v-else :class="path && environment ? 'issue' : 'field-help'">{{ resolution.issue }}</p>
        <div v-if="!preview" class="tools">
          <el-input v-model="newKey" :disabled="saving" aria-label="新增参数名" maxlength="64" placeholder="参数名，如 shopId"
            @keydown.enter.prevent="appendReference" />
          <el-select v-model="position" :disabled="saving" aria-label="引用位置">
            <el-option value="query" label="Query" />
            <el-option value="path" label="路径" />
            <el-option value="json" label="JSON 字段" :disabled="!hasBody" />
          </el-select>
          <el-button :disabled="saving" @click="appendReference">＋ 添加参数</el-button>
        </div>
        <p class="field-help">同名取值优先级为服务专属、环境公共、用例默认值。{{ preview
          ? '这里只预览请求，用例默认值在草稿中修改。' : '默认值随版本送审，请勿填写密码或令牌。' }}服务环境配置独立保存。</p>
      </div>
    </section>
    <template #footer>
      <p v-if="error" class="issue" role="alert">{{ error }}</p>
      <el-button :disabled="saving" @click="close">{{ preview ? '关闭' : '取消' }}</el-button>
      <el-button v-if="!preview" type="primary" :loading="saving" @click="save">保存草稿</el-button>
    </template>
  </el-dialog>
  <AutomationEnvironmentDialog v-if="configuring" :scope="scope" :catalog="catalog" service-mode
    :service-id="serviceId" :environment-id="environmentId" @saved="environmentSaved" @refresh="emit('refresh')" @close="configuring = false" />
</template>

<style scoped>
.top, .heading, .controls { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; overflow-wrap: anywhere; }
.top { margin-bottom: 10px; }
.top .el-select { max-width: 158px; }
.snapshot, .heading { background: #f5f8fe; padding: 12px 15px; }
.snapshot { border-radius: 10px; }
code { font: 12px/1.6 ui-monospace, monospace; overflow-wrap: anywhere; white-space: pre-wrap; }
.snapshot code, .output code { display: block; margin-top: 5px; color: #273f67; }
.grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0 14px; }
.grid.request { grid-template-columns: 110px minmax(0, 1fr) 115px; }
.el-form-item { min-width: 0; margin-bottom: 12px; }
.el-form .el-alert { margin-bottom: 14px; }
.parameters { border: 1px solid #dfe6f2; border-radius: 10px; overflow: hidden; margin-top: 14px; }
.controls { color: #526789; font-size: 12px; }
.controls .el-select { width: 112px; }
.param-row { display: grid; grid-template-columns: minmax(0, 1.1fr) minmax(0, 1.1fr) minmax(0, 1fr) 80px;
  gap: 10px; padding: 10px 14px; align-items: center; border-bottom: 1px solid #edf1f7; line-height: 1.6; }
.param-row small { display: block; }
.titles, small { color: #63778d; font-size: 12px; font-weight: 400; }
.source { display: inline-block; font-size: 12px; border-radius: 5px; padding: 2px 7px; background: #f1f4f9; }
.source[data-source="服务专属"] { background: #e6efff; color: #2658b0; }
.source[data-source="环境公共"] { background: #e7f6f1; color: #12715c; }
.source:not([data-source]) { background: #fff0ef; color: #b4343d; }
.output { padding: 12px 14px; }
.tools { display: grid; grid-template-columns: minmax(0, 1fr) 128px auto; gap: 10px; margin: 14px 0; }
.issue { color: #b5342e; text-align: left; margin: 0 0 12px; overflow-wrap: anywhere; }
@media (max-width: 620px) {
  .grid { grid-template-columns: minmax(0, 1fr); }
  .grid.request, .param-row, .tools { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .tools .el-input, .path { grid-column: 1 / -1; }
  .path { grid-row: 2; }
  .titles { display: none; }
  [data-label]::before { content: attr(data-label); display: block; font-size: 11px; color: #63778d; }
  .controls .el-select { width: 88px; }
}
</style>
