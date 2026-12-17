<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { onBeforeRouteLeave } from 'vue-router'
import { isAxiosError } from 'axios'
import { api } from '../api/client'
import type { Execution, Page, Report, Scene, SceneRow, Scope } from '../automation/model'
import { executePlan, matchesExecution, prepareExecution, type Observation } from '../automation/runner'
import { finishExecution, loadScene, startExecution } from '../automation/workspace'
import { message } from '../automation/useAutomation'

const props = defineProps<{ scope: Scope; initialId?: string }>()
const emit = defineEmits<{ close: []; completed: [report: Report] }>()
const options = shallowRef<SceneRow[]>([])
const scene = shallowRef<Scene>()
const id = ref(props.initialId || '')
const environment = ref('')
const loading = ref(false)
const error = ref('')
const stage = ref<'preview' | 'starting' | 'running' | 'saving' | 'retry' | 'uncertain'>('preview')
const active = computed(() => ['starting','running','saving'].includes(stage.value))
const run = shallowRef<Execution>()
const step = ref(0)
const cancel = new AbortController()
let request: AbortController | undefined
let observations: Observation[] | null = null
let disposed = false
const preview = computed(() => {
  if (!scene.value || !environment.value) return {}
  try { return { plan: prepareExecution(scene.value, environment.value) } }
  catch (cause) { return { problem: message(cause) } }
})
const hasWrite = computed(() => scene.value?.cases.some(item => item.method !== 'GET'))

async function selectScene(next: string) {
  if (active.value) return
  request?.abort()
  const { signal } = request = new AbortController()
  loading.value = true
  const previous = id.value === next ? environment.value : ''
  scene.value = undefined
  environment.value = error.value = ''
  id.value = next
  try {
    const loaded = await loadScene(props.scope, next, signal)
    if (signal.aborted) return
    if (loaded.departmentId !== props.scope.departmentId || loaded.businessLineId !== props.scope.businessLineId ||
        loaded.id !== next) throw new Error('场景归属发生变化，请重新选择')
    scene.value = loaded
    const environments = loaded.environments
    environment.value = environments.find(item => item.id === previous)?.id ||
      (environments.length === 1 ? environments[0].id : '')
  } catch (cause) { if (!signal.aborted) error.value = message(cause) }
  finally { if (!signal.aborted) loading.value = false }
}
onMounted(async () => {
  if (id.value) return selectScene(id.value)
  const { signal } = request = new AbortController()
  loading.value = true
  try {
    const items: SceneRow[] = []
    for (let page = 1; ; page++) {
      const { data } = await api.get<Page<SceneRow>>('/automation/scenes', {
        params: { ...props.scope, page, pageSize: 200 }, signal,
      })
      items.push(...data.items)
      if (!data.items.length || items.length >= data.total) break
    }
    options.value = items
    if (!items.length) error.value = '当前业务线没有可执行场景，请先到场景管理新增场景。'
  } catch (cause) { if (!signal.aborted) error.value = message(cause) }
  finally { loading.value = false }
})
function close() {
  if (!active.value && (stage.value !== 'retry' || window.confirm('回执尚未保存，关闭后不能在此重试。确定关闭？'))) emit('close')
}
function stop() {
  if (stage.value === 'running' && window.confirm('停止当前和后续请求？已发送的请求无法撤回。')) cancel.abort()
}
function beforeUnload(event: BeforeUnloadEvent) {
  if (active.value || stage.value === 'retry') { event.preventDefault(); event.returnValue = true }
}
onMounted(() => window.addEventListener('beforeunload', beforeUnload))
onBeforeRouteLeave(() => !active.value && (stage.value !== 'retry' || window.confirm('执行回执尚未保存，确认离开？')))
onBeforeUnmount(() => {
  disposed = true
  request?.abort()
  cancel.abort()
  window.removeEventListener('beforeunload', beforeUnload)
})
async function submit() {
  if (!run.value || stage.value === 'saving') return
  stage.value = 'saving'
  try {
    const report = await finishExecution(props.scope, run.value.id, observations)
    if (!disposed) emit('completed', report)
  } catch (cause) {
    error.value = '回执保存失败，' + message(cause)
    stage.value = 'retry'
  }
}
async function start() {
  const plan = preview.value.plan
  if (!plan || stage.value !== 'preview' || loading.value) return
  stage.value = 'starting'
  error.value = ''
  try {
    const token = Array.from(crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2, '0')).join('')
    const started = await startExecution(props.scope, plan, token)
    if (disposed) return
    run.value = started
    if (!matchesExecution(plan, started)) {
      stage.value = 'uncertain'
      error.value = '该启动请求已处理或版本不匹配，未发送目标请求。请先查看执行记录。'
      return
    }
  } catch (cause) {
    if (disposed) return
    const status = isAxiosError(cause) ? cause.response?.status : undefined
    if (status === 409) {
      stage.value = 'preview'
      await selectScene(plan.sceneId)
      if (!error.value) error.value = '场景、环境或用例已变更，请核对更新后的预览再执行。'
    } else {
      stage.value = status && status < 500 ? 'preview' : 'uncertain'
      error.value = message(cause) + (stage.value === 'uncertain' ? '。启动结果未知，请先查看执行记录。' : '')
    }
    return
  }
  stage.value = 'running'
  try {
    observations = await executePlan(plan, cancel.signal, index => { step.value = index + 1 })
  } catch (cause) {
    if (!cancel.signal.aborted) error.value = message(cause)
    observations = null
  }
  if (!disposed) await submit()
}
</script>
<template>
  <el-dialog :model-value="true" title="执行场景" width="min(760px,94vw)" top="7vh" :before-close="close"
    :show-close="!active" :close-on-click-modal="false">
    <div v-loading="loading" class="run-preview">
      <div class="choices">
        <label>执行场景
          <strong v-if="initialId">{{ scene?.name }}</strong>
          <el-select v-else :model-value="id" filterable aria-label="执行场景" :disabled="stage !== 'preview'" @change="selectScene">
            <el-option v-for="s in options" :key="s.id" :value="s.id" :label="s.name" />
          </el-select>
        </label>
        <label>运行环境（单选）
          <el-select v-model="environment" aria-label="运行环境" :disabled="!scene || stage !== 'preview'" placeholder="请选择运行环境">
            <el-option v-for="env in scene?.environments" :key="env.id" :value="env.id" :label="env.name" />
          </el-select>
        </label>
      </div>
      <el-alert v-if="scene && !scene.environments.length" title="请先为当前业务线配置环境。" :closable="false" />
      <el-alert v-if="preview.problem" type="error" :title="preview.problem" :closable="false" />
      <template v-if="preview.plan">
        <el-alert :type="hasWrite ? 'warning' : 'info'" :closable="false"
          :title="hasWrite ? '包含非 GET 请求，可能修改目标数据。请核对域名和参数，已发请求不可撤回。' : '由当前浏览器发起请求，目标服务需允许跨域访问。'" />
        <strong>{{ preview.plan.steps.length }} 条用例 · 环境版本 {{ preview.plan.environmentRevision }} · 单次超时 {{ preview.plan.timeoutMs / 1000 }} 秒</strong>
        <section v-for="(c,i) in preview.plan.steps" :key="c.caseId" :class="{ current: stage==='running' && step === i + 1 }">
          <b>{{ i+1 }}. {{ c.name }} <el-tag size="small" type="success">V{{ c.versionNo }} 生效中</el-tag></b>
          <span class="muted">{{ c.serviceName }} · 预期 {{ c.expectedStatus }}</span>
          <code>{{ c.method }} {{ c.url }}</code><code v-if="c.body">{{ c.body }}</code>
        </section>
      </template>
    </div>
    <template #footer>
      <el-alert v-if="error" :title="error" type="error" :closable="false" />
      <div class="run-controls">
        <span v-if="run">{{ run.executionNo }} · {{ step }} / {{ preview.plan?.steps.length }}</span>
        <el-button v-if="!active" @click="close">关闭</el-button>
        <el-button v-if="stage === 'preview'" :disabled="!preview.plan || loading" type="primary" @click="start">确认执行</el-button>
        <el-button v-else-if="stage === 'running'" type="danger" @click="stop">停止执行</el-button>
        <el-button v-else-if="stage === 'retry'" type="primary" @click="submit">仅重试回执</el-button>
        <el-button v-else-if="active" loading>{{ stage === 'starting' ? '正在校验' : '保存回执' }}</el-button>
      </div>
    </template>
  </el-dialog>
</template>
<style scoped>
.run-preview { max-height:60vh; overflow:auto; overflow-wrap:anywhere; padding-right:4px }
.choices { display:grid; grid-template-columns:1fr 1fr; gap:12px; margin-bottom:14px }
.choices label { display:grid; gap:6px; min-width:0 }
section { display:flex; flex-wrap:wrap; justify-content:space-between; gap:8px; padding:14px 0; border-bottom:1px solid #e4ebf5 }
.current { background:#f0f6ff }
code { width:100%; font-size:13px; color:#37517b; white-space:pre-wrap }
.run-controls { display:flex; align-items:center; justify-content:flex-end; gap:8px; flex-wrap:wrap }
.run-controls span { margin-right:auto; font-variant-numeric:tabular-nums; font-size:13px }
@media(max-width:600px){.choices{grid-template-columns:1fr}}
</style>
