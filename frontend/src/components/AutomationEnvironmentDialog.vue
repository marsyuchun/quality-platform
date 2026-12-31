<script setup lang="ts">
import { computed, nextTick, onMounted, ref, shallowRef } from 'vue'
import { ElMessageBox } from 'element-plus'
import { variablesFromRows, type Catalog, type Scope, type Environment, type ServiceConfig } from '../automation/model'
import { validateTarget } from '../automation/runner'
import { confirmDiscard, useScopeLabel, useServiceOptions } from '../automation/cases'
import { message } from '../automation/useAutomation'
import { removeEnvironment, saveEnvironment, saveServiceConfig } from '../automation/workspace'
import { ElMessage } from '../ui'

const props = defineProps<{
  scope: Scope; catalog: Catalog; serviceId?: string; environmentId?: string; serviceMode?: boolean
}>()
const emit = defineEmits<{ close: []; refresh: []; saved: [env: Environment, serviceId: string] }>()
const label = useScopeLabel(props)
const environments = computed(() => props.catalog.environments.filter(item =>
  item.departmentId === props.scope.departmentId && item.businessLineId === props.scope.businessLineId))
const { items: services, loading, error: serviceError, load } = useServiceOptions(props.scope)
const mode = ref<'list' | 'environment' | 'service'>('list')
const editing = shallowRef<Environment>()
const deleting = shallowRef<Environment>()
const serviceId = ref('')
const origin = window.location.origin
const name = ref(''), baseUrl = ref(''), seconds = ref(10)
const saving = ref(false), error = ref('')
const variableList = ref<HTMLElement>()
const variables = ref<{ id: number; key: string; value: string }[]>([])
let nextId = 0

const service = computed(() => services.value.find(item => item.id === serviceId.value))
const config = computed(() => editing.value?.serviceConfigs[serviceId.value])
const title = computed(() => mode.value === 'service' ? '服务环境配置' : mode.value === 'list'
  ? '配置环境' : editing.value ? '编辑环境' : '新增环境')
const merged = computed(() => {
  if (!editing.value || mode.value !== 'service') return
  const common = editing.value.variables
  try {
    const specific = variablesFromRows(variables.value)
    return Object.entries({ ...common, ...specific }).map(([key, value]) => ({
      key, value, source: !Object.hasOwn(specific, key) ? '环境公共'
        : Object.hasOwn(common, key) ? '服务专属，覆盖公共值 ' + common[key] : '服务专属',
    }))
  } catch { return }
})

const form = computed(() => JSON.stringify([name.value, baseUrl.value, seconds.value, variables.value]))
const original = ref('')
async function leave() {
  return !saving.value && confirmDiscard(mode.value !== 'list' && original.value !== form.value)
}
async function close() {
  if (await leave()) emit('close')
}
async function cancel() {
  if (!await leave()) return
  if (props.serviceMode) return emit('close')
  mode.value = 'list'
  error.value = ''
  editing.value = undefined
}
function edit(env?: Environment, selected?: string) {
  error.value = ''
  deleting.value = undefined
  editing.value = env
  serviceId.value = selected ?? ''
  const source = selected ? env?.serviceConfigs[selected] : env
  name.value = env?.name ?? ''
  baseUrl.value = source?.baseUrl ?? ''
  seconds.value = env ? env.timeoutMs / 1000 : 10
  variables.value = Object.entries(source?.variables ?? {}).map(([key, value]) => ({ id: ++nextId, key, value }))
  mode.value = selected !== undefined ? 'service' : 'environment'
  original.value = form.value
}
async function configure(env: Environment, id?: string) {
  edit(env, id || '')
  if (!services.value.length) await load()
  if (mode.value === 'service') edit(env, services.value.find(item => item.id === id)?.id || services.value[0]?.id || '')
}
async function select(envId: string, selected: string) {
  const env = environments.value.find(item => item.id === envId)
  if (env && await leave()) edit(env, selected)
}
onMounted(() => {
  if (!props.serviceMode) return
  const env = environments.value.find(item => item.id === props.environmentId) || environments.value[0]
  if (env) void configure(env, props.serviceId)
})
async function addVariable() {
  if (variables.value.length >= 50) return
  variables.value.push({ id: ++nextId, key: '', value: '' })
  await nextTick()
  variableList.value?.lastElementChild?.querySelector('input')?.focus()
}
async function saveConfig(env: Environment, reset: boolean) {
  if (!service.value) throw new Error('请选择当前业务线的服务')
  const changes: ServiceConfig = reset ? { variables: {} } :
    { baseUrl: baseUrl.value.trim() || undefined, variables: variablesFromRows(variables.value) }
  if (changes.baseUrl) validateTarget({ baseUrl: changes.baseUrl, timeoutMs: env.timeoutMs })
  if (!changes.baseUrl && !Object.keys(changes.variables).length) {
    if (!config.value) throw new Error('当前已继承环境公共配置，请填写专属地址或参数')
    await ElMessageBox.confirm('将清除「' + service.value.name + '」在 ' + env.name + ' 的专属地址和参数，重新使用环境公共配置。', '恢复继承', {
      type: 'warning', confirmButtonText: '确认恢复', cancelButtonText: '取消',
    })
  }
  return saveServiceConfig(props.scope, env, service.value.id, changes)
}
async function submit(reset = false) {
  if (saving.value) return
  error.value = ''
  saving.value = true
  try {
    if (deleting.value) {
      await removeEnvironment(deleting.value)
      ElMessage.success('环境已删除，场景和历史报告已保留')
    } else {
      const saved = mode.value === 'service' && editing.value
        ? await saveConfig(editing.value, reset)
        : await saveEnvironment({
          ...props.scope, name: name.value, baseUrl: baseUrl.value, timeoutMs: Math.round(seconds.value * 1000),
          variables: variablesFromRows(variables.value),
        }, editing.value)
      ElMessage.success(mode.value === 'service' ? '服务环境配置已保存' : '环境已保存')
      emit('saved', saved, serviceId.value)
    }
    emit('refresh')
    emit('close')
  } catch (cause) {
    if (cause !== 'cancel' && cause !== 'close') error.value = message(cause)
  } finally { saving.value = false }
}
</script>

<template>
  <el-dialog :model-value="true" :title="title" width="min(730px, 96vw)" append-to-body
    :show-close="!saving" :close-on-click-modal="false" :close-on-press-escape="!saving" :before-close="close">
    <el-form label-position="top" class="environment-form" :disabled="saving" @submit.prevent>
      <p class="scope">{{ label }}</p>
      <section v-if="mode === 'list'">
        <div class="title-row">
          <h2>环境列表 <span>{{ environments.length }}</span></h2>
          <el-button type="primary" @click="edit()">＋ 新增环境</el-button>
        </div>
        <p class="field-help">同一环境可共用地址与参数，也可按服务单独配置。</p>
        <p v-if="!environments.length" class="empty-caption">当前业务线尚无环境。请先新增环境，再配置服务专属地址和参数。</p>
        <div v-for="env in environments" :key="env.id" class="environment-row">
          <div class="address">
            <strong>{{ env.name }}</strong><span>版本 {{ env.revision }} · 超时 {{ env.timeoutMs / 1000 }} 秒</span>
            <code>{{ env.baseUrl }}</code>
            <div class="field-help">公共参数 · {{ Object.keys(env.variables).join('、') || '无' }}</div>
            <div class="field-help">{{ Object.keys(env.serviceConfigs).length }} 个服务单独配置</div>
          </div>
          <div v-if="deleting?.id === env.id" class="confirm">
            <span>删除环境将同时移除专属配置，历史报告保留。</span>
            <el-button link @click="deleting = undefined">取消</el-button>
            <el-button type="danger" link :loading="saving" @click="submit()">确认删除</el-button>
          </div>
          <div v-else>
            <el-button type="primary" link @click="edit(env)">编辑</el-button>
            <el-button type="primary" link @click="configure(env)">服务配置</el-button>
            <el-button v-if="env.canDelete" type="danger" link @click="deleting = env">删除</el-button>
          </div>
        </div>
      </section>
      <section v-else v-loading="loading">
        <div v-if="mode === 'service' && editing" class="selectors">
          <el-form-item label="平台服务" required>
            <el-select :model-value="serviceId" aria-label="平台服务" filterable :disabled="loading" @change="select(editing!.id, $event)">
              <el-option v-for="item in services" :key="item.id" :value="item.id" :label="item.name" />
            </el-select>
          </el-form-item>
          <el-form-item label="运行环境" required>
            <el-select :model-value="editing.id" aria-label="运行环境" filterable :disabled="loading" @change="select($event, serviceId)">
              <el-option v-for="item in environments" :key="item.id" :value="item.id" :label="item.name" />
            </el-select>
          </el-form-item>
        </div>
        <div v-else class="settings">
          <el-form-item label="环境名称" required>
            <el-input v-model="name" maxlength="40" aria-label="环境名称" placeholder="例如，联调环境" />
          </el-form-item>
          <el-form-item label="超时时间（秒）" required>
            <el-input-number v-model="seconds" aria-label="超时时间（秒）" :min="1" :max="60" :step="1" />
          </el-form-item>
        </div>
        <el-alert v-if="mode === 'service' && !loading && !service" type="warning" :closable="false"
          :title="serviceError || '请先在服务管理新增服务'" />
        <template v-if="mode === 'environment' || service">
          <el-form-item v-if="mode === 'service'" label="服务前置 URL">
            <el-input v-model="baseUrl" maxlength="500" placeholder="留空继承环境公共地址" />
            <p class="field-help">环境公共地址　<code>{{ editing?.baseUrl }}</code></p>
          </el-form-item>
          <el-form-item v-else label="环境公共前置 URL" required>
            <el-input v-model="baseUrl" maxlength="500" aria-label="环境公共前置 URL" placeholder="https://api.example.com">
              <template #append><el-button @click="baseUrl = origin">使用本站地址</el-button></template>
            </el-input>
            <p class="field-help">请求路径会追加到此地址。使用 HTTP 或 HTTPS，请勿填写账号、密码或令牌。</p>
          </el-form-item>
          <div class="title-row">
            <h2>{{ mode === 'service' ? '服务专属参数' : '环境公共参数' }} <span>{{ variables.length }} / 50</span></h2>
            <el-button type="primary" link :disabled="variables.length >= 50" @click="addVariable">＋ 添加参数</el-button>
          </div>
          <p class="field-help">用例中使用 <code v-pre>{{orderId}}</code> 引用参数。参数名区分大小写。本部门成员均可查看，请勿填写敏感信息。</p>
          <div ref="variableList">
            <div v-for="(variable, index) in variables" :key="variable.id" class="variable">
              <el-input v-model="variable.key" maxlength="64" :aria-label="'参数名 ' + (index + 1)" placeholder="参数名，如 orderId" />
              <el-input v-model="variable.value" maxlength="500" :aria-label="'参数值 ' + (index + 1)" placeholder="参数值，如 1001" />
              <el-button type="danger" link :aria-label="'删除参数 ' + (index + 1)" @click="variables.splice(index, 1)">删除</el-button>
            </div>
          </div>
          <div v-if="mode === 'service' && editing" class="preview">
            <h2>合并预览 <span>服务专属参数优先于同名环境公共参数</span></h2>
            <p class="field-help">{{ baseUrl.trim() ? '服务专属地址' : '继承公共地址' }}　<code>{{ baseUrl.trim() || editing.baseUrl }}</code></p>
            <p v-for="item in merged" :key="item.key" class="field-help"><code>{{ item.key }} = {{ item.value }}</code>　{{ item.source }}</p>
            <p v-if="!merged" class="field-help">请补全参数名和值，确保名称有效且不重复。</p>
          </div>
          <p class="field-help">{{ mode === 'service' ? '保存后影响该服务在所选环境的后续执行。取消用例草稿不会撤回配置。'
            : '公共配置供本环境所有未设置专属值的服务继承，已配置的专属值和历史报告不受影响。' }}</p>
        </template>
      </section>
    </el-form>
    <template #footer>
      <p v-if="error" class="form-error" role="alert">{{ error }}</p>
      <template v-if="mode !== 'list'">
        <el-button :disabled="saving" @click="cancel">取消</el-button>
        <el-button v-if="mode === 'service' && config" link type="primary" :disabled="saving" @click="submit(true)">恢复继承</el-button>
        <el-button type="primary" :loading="saving" :disabled="mode === 'service' && (!service || loading)" @click="submit()">
          {{ mode === 'service' ? '保存配置' : '保存环境' }}
        </el-button>
      </template>
      <el-button v-else :disabled="saving" @click="close">关闭</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.environment-form { color: #23354d; overflow-wrap: anywhere; }
.environment-form .el-form-item { min-width: 0; margin-bottom: 16px; }
.scope { margin: 0 0 14px; font-size: 13px; color: #63778d; }
.selectors, .settings { display: grid; gap: 0 14px; grid-template-columns: repeat(2, minmax(0, 1fr)); }
.settings { grid-template-columns: minmax(0, 1fr) 170px; }
.settings .el-input-number { width: 100%; }
.variable { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.5fr) auto; gap: 10px; margin-top: 10px; }
.title-row, .environment-row { display: flex; align-items: center; justify-content: space-between; gap: 14px; }
h2 span, .address span { font-size: 12px; color: #63778d; margin-left: 8px; font-weight: 400; }
.empty-caption { padding: 28px 0 16px; }
.environment-row, .preview { border: 1px solid #e2e8f1; padding: 14px; border-radius: 9px; margin-top: 12px; }
.preview { background: #f6f9fe; }
.address { min-width: 0; flex: 1; }
.address code { display: block; margin-top: 5px; line-height: 1.5; color: #546980; }
.confirm span { color: #b5342e; margin: 0 8px 0 0; }
.confirm { flex: 1; line-height: 1.6; }
.form-error { color: #b5342e; text-align: left; margin: 0 0 12px; }
@media (max-width: 580px) {
  .selectors, .settings { grid-template-columns: minmax(0, 1fr); }
  .environment-row { align-items: stretch; flex-direction: column; }
  .variable { grid-template-columns: minmax(0, 1fr) auto; padding-top: 10px; border-top: 1px solid #e6ecf4; }
  .variable > .el-input:nth-child(2) { grid-row: 2; grid-column: 1 / -1; }
}
</style>
