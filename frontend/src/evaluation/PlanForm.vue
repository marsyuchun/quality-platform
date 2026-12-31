<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import EvalDrawer from './EvalDrawer.vue'
import { useEvaluation, type Revision, type Row } from './workspace'

const w = useEvaluation()
const emit = defineEmits<{ close: []; saved: [id: string] }>()
const schemes = ref<Revision[]>([]), cases = ref<Revision[]>([]), environments = ref<Revision[]>([])
const sources = ref<Row[]>([]), suites = ref<Revision[]>([])
const modes = w.dict('执行方式').filter(m => m.enabled)
const mode = ref(modes[0]?.code || ''), title = ref(''), schemeId = ref(''), environment = ref(''), suite = ref('')
const selected = ref<string[]>([]), source = ref(''), raw = ref(''), preview = ref<Row>()
const busy = ref(false), repeats = ref(1), scope = ref(false), budget = ref(200)
const included = computed(() => schemes.value.find(s => s.id === schemeId.value)?.body.bindings?.map((b: Row) => b.caseRevisionId) || [])
const eligible = computed(() => cases.value.filter(c => included.value.includes(c.id)))
const active = async (kind: string) => (await w.assets(kind)).filter(a => a.stage === 'published')
onMounted(() => w.run(async () => {
  const [s,c,e,r,g] = await Promise.all([active('scheme'), active('case'), active('environment'),
    w.all<Row>('/batches', {agentId:w.agentId,state:'completed'}), active('suite')])
  schemes.value = s; cases.value = c; environments.value = e; sources.value = r; suites.value = g
  schemeId.value = s[0]?.id || ''
}))
watch([suite, schemeId], () => {
  const ids = suites.value.find(s => s.id === suite.value)?.body.caseRevisionIds
  selected.value = eligible.value.filter(c => !ids || ids.includes(c.id)).map(c => c.id)
})
watch([raw, mode], () => { preview.value = undefined })
async function loadFile(event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0]
  if (!file) return
  await w.run(async () => {
    if (file.size > 4 * 1024 * 1024) throw new Error('单份上传不能超过 4 MB')
    raw.value = await file.text()
  })
}
function validate() {
  w.run(async () => {
    const s = raw.value.trim()
    const rows = s.startsWith('[') ? JSON.parse(s) : s.split(/\r?\n/).filter(Boolean).map(l => JSON.parse(l))
    preview.value = await w.post('/inputs/preview', {agentId:w.agentId, rows})
    if (preview.value?.ok) selected.value = [...new Set<string>(preview.value.rows.map((r: Row) => r.caseRevisionId))]
  })
}
async function save() {
  busy.value = true
  try {
    await w.run(async () => {
      if (!title.value.trim() || !selected.value.length || !schemeId.value) throw new Error('请填写计划名称、方案版本和用例范围')
      if (mode.value === 'offline' && !preview.value?.ok) throw new Error('请先预览输入包并处理无效行')
      if (mode.value === 'online' && !environment.value) throw new Error('请选择执行环境')
      if (mode.value === 'replay' && !source.value) throw new Error('请选择来源批次')
      if (selected.value.some(id => !included.value.includes(id))) throw new Error('所选方案未覆盖输入包中的部分用例')
      const extras = mode.value === 'online' ? { environmentRevisionId:environment.value, repeats:repeats.value, scopeApproved:scope.value }
        : mode.value === 'offline' ? {inputId:preview.value?.inputId,inputHash:preview.value?.inputHash} : {sourceBatchId:source.value}
      const saved = await w.post('/plans', {agentId:w.agentId,title:title.value.trim(),mode:mode.value,schemeRevisionId:schemeId.value,
        caseRevisionIds:selected.value,suiteRevisionId:suite.value || undefined,budget:budget.value,...extras})
      emit('saved', saved.id)
    })
  } finally {busy.value = false}
}
</script>
<template>
  <EvalDrawer title="新建评测计划" :busy="busy" @close="emit('close')">
    <div class="ev-grid">
      <label class="ev-full">计划名称<input v-model="title" placeholder="如 核心场景回归" maxlength="120"></label>
      <label>执行方式<select v-model="mode"><option v-for="m in modes" :key="m.id" :value="m.code">{{ m.label }}</option></select></label>
      <label>生效方案<select v-model="schemeId"><option v-for="s in schemes" :key="s.id" :value="s.id">{{ s.title }} · 第 {{s.versionNo}} 版</option></select></label>
    </div>
    <p v-if="!schemes.length" class="ev-help">暂无生效方案，请先在 <button class="ev-link" @click="w.go('score')">评测方案</button> 配置用例绑定并发布。</p>
    <template v-if="mode==='online'">
      <div class="ev-help">智能体当前版本　{{ w.agent.versionNo || '尚未设置，预检将阻断' }}。每个试验新建独立会话，启动后会向受控环境发送真实请求。</div>
      <div class="ev-grid">
        <label>执行环境<select v-model="environment"><option value="">请选择生效环境</option><option v-for="e in environments" :key="e.id" :value="e.id">{{e.title}} · 第 {{e.versionNo}} 版</option></select></label>
        <label>每项必测次数<input v-model.number="repeats" type="number" min="1" max="5"></label>
      </div>
      <label><input v-model="scope" type="checkbox"> 我已确认本次验收的场景、角色和必测范围</label>
    </template>
    <template v-else-if="mode==='replay'">
      <p class="ev-help">使用来源批次的版本和观测重新判定。不会请求被测智能体。</p>
      <label>历史批次<select v-model="source"><option value="">请选择已完成批次</option>
        <option v-for="b in sources" :key="b.id" :value="b.id">{{b.title}} · {{b.versionNo || '未知'}} · {{b.id.slice(0,8)}}</option></select></label>
    </template>
    <template v-else>
      <p class="ev-help">选择脱敏的 JSON 数组或 JSONL 文件。记录按来源版本拆批，缺失版本标记为未知。外部原分仅作对账，缺少证据的检查项待核。</p>
      <input type="file" accept=".json,.jsonl,application/json" @change="loadFile">
      <details><summary>输入字段说明</summary>
        <p>每行包含 sourceId（来源条目）、caseRevisionId（下方用例版本 ID）、versionNo（来源版本，可空）、observed（方案映射中的实际字段和值）、channels（取证渠道数组）、gates（经独立核实的各门禁编号及布尔结果）。</p>
        <p>多轮记录将每步响应和实测字段放在 observed 的对应步骤下，例如 {"s1":{"action":"clarify"},"s2":{"action":"answer","count":2}}。缺少明确的动作时保留为待证。</p>
        <small>例如门禁结果为 true 表示核实通过，false 表示确认违规。仅有最终回答时不能填报工具调用或读写审计。</small>
      </details>
      <label>粘贴或检查原始记录<textarea v-model="raw" rows="4" placeholder="输入不含凭据的评测记录"></textarea></label>
      <div class="ev-actions"><button class="ev-button" :disabled="!raw" @click="validate">预览输入</button><span v-if="preview">{{preview.ok ? '校验通过' : '需修正'}} · {{preview.total}} 条有效记录</span></div>
      <div v-if="preview" class="ev-table"><table><thead><tr><th>行</th><th>来源</th><th>智能体版本</th><th>校验</th></tr></thead>
        <tbody><tr v-for="r in preview.rows" :key="r.line"><td>{{r.line}}</td><td>{{r.sourceId}}</td><td>{{r.versionNo || '未知'}}</td><td>{{r.reason || (r.state==='duplicate'?'重复跳过':'可用')}}</td></tr></tbody></table></div>
    </template>
    <div class="ev-grid"><label>评测集<select v-model="suite"><option value="">按方案选择</option><option v-for="s in suites" :key="s.id" :value="s.id">{{s.title}} · 第 {{s.versionNo}} 版</option></select></label>
      <label>试验数预算<input v-model.number="budget" type="number" min="1" max="500"></label></div>
    <h3>必测用例 · 已选 {{selected.length}} / {{eligible.length}}</h3>
    <div class="case-list">
      <label v-for="c in eligible" :key="c.id"><input type="checkbox" v-model="selected" :value="c.id">
        {{c.body.case_id}} · {{c.title}} · 第 {{c.versionNo}} 版 <small>版本 ID　{{c.id}}</small></label>
    </div>
    <template #footer><button class="ev-button" @click="emit('close')">取消</button><button class="ev-primary" :disabled="busy || !mode" @click="save">保存并预检</button></template>
  </EvalDrawer>
</template>
<style scoped>
.case-list{display:grid;gap:9px;max-height:240px;overflow:auto}.case-list label{border:1px solid var(--ev-line);padding:9px;border-radius:9px}.case-list small{padding-left:20px}input[type=file]{max-width:100%}textarea{width:100%}
</style>
