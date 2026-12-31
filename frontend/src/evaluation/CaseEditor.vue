<script setup lang="ts">
import { computed, nextTick, reactive, ref } from 'vue'
import { actions, assertCase, buildCase, channels, dimensions, editorState, emptyCase, modules, newCheck, replies, upgradeLegacy } from './caseModel'
import { errorText, splitList, stageLabel, useEvaluation, type Row, type Revision } from './workspace'
import CaseHelp from './CaseHelp.vue'
import EvalDrawer from './EvalDrawer.vue'
import CaseJsonField from './CaseJsonField.vue'

const props = defineProps<{
  source?: Revision
  copy?: boolean
  assets: Record<string, Revision[]>
  scenarioId?: string
}>()
const emit = defineEmits<{ close: []; saved: [] }>()
const w = useEvaluation()
const original = props.source
const editing = !!original && !props.copy
const title = ref((original?.title || '') + (props.copy ? ' 副本' : ''))
const base = emptyCase(w.agent.agentKey, w.departmentId, w.userId)
const legacy = !!original && !['2.0','2.1'].includes(original.body.schema_version)
const source = legacy && original ? upgradeLegacy(original.body, base) : original?.body || base
const editor = reactive(editorState(source, original?.lastCheckNo))
const { data, items } = editor
const collapsed = new Set(items.filter(c => c.desc).map(c => c.id))
const { tags, spec } = data
const form = ref<HTMLFormElement>(), busy = ref(false), error = ref(''), validation = ref(''), preview = ref('')
const previewEl = ref<HTMLElement>()
const guide = ref<InstanceType<typeof CaseHelp>>()
const confirmLegacy = ref(false)
const plus = computed(() => data.schema_version === '2.1')
const processTypes = w.dict('评测维度').filter(t => ['D2', 'D3', 'D4', 'D5'].includes(t.code))
const tagFields = [
  { key: 'interaction', label: '交互入口', choices: { plain: '普通问答', dialogue: '多轮对话', followup: '追问', card_followup: '卡片追问' } },
  { key: 'capabilities', label: '涉及能力', choices: { intent: '意图', memory: '记忆', tool: '工具', skill: '技能', knowledge: '知识', answer: '回答', recommend: '推荐', flow: '流程' } },
  { key: 'risk_focus', label: '风险标签', choices: { access: '权限', readonly: '只读', isolation: '隔离', grounding: '事实依据' } },
]
const conditions = computed(() => (spec.steps || []).flatMap((step: Row, index: number) =>
  step.allowed_next.map((action: string) => ({
    label: '第 ' + (index + 1) + ' 步 · ' + replies[action],
    value: { step: step.id, action },
  }))))

function selectable(kind: string, current?: string) {
  return props.assets[kind].filter(v => v.stage === 'published' || v.id === current)
}
function assetLabel(v: Revision) {
  return v.title + ' · 第 ' + v.versionNo + ' 版' + (v.stage === 'published' ? '' : '（' + stageLabel(v.stage) + '）')
}
function selectScenario() {
  const selected = props.assets.scenario.find(x => x.id === data.scenarioRevisionId)
  if (plus.value) {
    data.scenario_id = selected?.id || ''
    data.requirement_ids = selected?.body.requirementRevisionId ? [selected.body.requirementRevisionId] : []
  }
  if (!selected) return
  tags.scenario = selected.title
  if (selected.body.module in modules) tags.module = selected.body.module
  if (!title.value) title.value = selected.title
}
const identities = computed(() => selectable('identity', data.identityRevisionId).filter(v =>
  v.id === data.identityRevisionId || (v.body.fixtureRevisionId === data.fixtureRevisionId && v.body.enabled !== false)))
const acls = computed(() => selectable('acl', data.aclRevisionId).filter(v => v.id === data.aclRevisionId ||
  v.body.identityRevisionId === data.identityRevisionId))
const identity = computed(() => identities.value.find(i => i.id === data.identityRevisionId)?.body)
const matrix = computed(() => acls.value.find(v => v.id === data.aclRevisionId)?.body)
const fixture = computed(() => props.assets.fixture.find(v => v.id === data.fixtureRevisionId)?.body)
function selectIdentity() {
  const v = identities.value.find(i => i.id === data.identityRevisionId)
  data.aclRevisionId = ''
  tags.actor = v?.body.alias || ''
  tags.role = v?.body.identityType === 'sales' ? 'sales' : ['company_l1', 'company_l2'].includes(v?.body.identityType) ? 'manager' : 'pending'
}
function selectFixture() {
  const v = props.assets.fixture.find(f => f.id === data.fixtureRevisionId)
  tags.fixture_id = v?.body.fixtureId || ''
  if (plus.value && v?.body.sourceGroup) data.source_group = v.body.sourceGroup
  data.identityRevisionId = ''
  selectIdentity()
}
if (props.copy) {
  Object.assign(data, { case_id: '', case_version: 1, review_status: 'draft' })
  for (const c of items) delete c.truth_ref
  delete spec.card_refs
}
if (!original && props.scenarioId) {
  data.scenarioRevisionId = props.scenarioId
  selectScenario()
}
function upgrade() {
  Object.assign(data, { schema_version: '2.1', department_id: w.departmentId, owner_id: w.userId, purpose: 'regression',
    scenario_id: data.scenarioRevisionId || '', requirement_ids: [], goal: '', source_group: '' })
  const selected = props.assets.scenario.find(x => x.id === data.scenarioRevisionId)
  if (selected?.body.requirementRevisionId) data.requirement_ids.push(selected.body.requirementRevisionId)
  for (const c of items) {
    c.required_for_acceptance ??= true
    c.judge ??= c.assert ? 'rule' : c.nature === 'subjective' ? 'rubric' : 'manual'
    c.rule_version ??= '1'
  }
}
function addStep(text = '') {
  spec.steps.push({ id: 's' + (++editor.lastStepNo), action: 'ask', text, allowed_next: ['answer'] })
}
function removeStep(i: number) {
  const id = spec.steps[i].id
  const refs = [
    ...spec.steps.filter((s: Row) => s.source_step === id || Object.values(s.next_by_action || {}).includes(id)),
    ...items.filter(c => c.at === id || c.applies_when?.step === id),
  ].map(c => c.id)
  if (refs.length) {
    error.value = '请先调整以下步骤或检查项对 ' + id + ' 的引用：' + refs.join('、')
    return
  }
  spec.steps.splice(i, 1)
  error.value = ''
}
function changeAction(step: Row) {
  if (step.action === 'ask') {
    delete step.source_step
    delete step.selector
  }
}
function changeTurns() {
  if (data.scenario_type === 'multi_turn' && !spec.steps?.length) {
    spec.steps = []
    addStep(spec.task || '')
    addStep()
    tags.interaction = ['dialogue']
  } else if (data.scenario_type === 'single_turn') {
    if (spec.steps.length > 1 || items.some(c => c.at !== 'task' || c.applies_when?.step)) {
      data.scenario_type = 'multi_turn'
      error.value = '请先将检查项改为任务结束时，清理分支条件并移除多余步骤，再切换为单轮。'
      return
    }
    spec.task = spec.steps?.[0]?.text || ''
    delete spec.steps
    tags.interaction = ['plain']
  }
  error.value = ''
}
function changeNature(c: Row) {
  if (c.nature === 'subjective') {
    delete c.assert
    c.anchors = { 0: '', 3: '', 5: '' }
    if (c.type === 'action') c.type = 'content'
    if (plus.value) c.judge = 'rubric'
  } else {
    delete c.anchors
    if (plus.value) c.judge = 'manual'
  }
}
function cloneCheck(c: Row, i: number) {
  const copy = JSON.parse(JSON.stringify(c))
  copy.id = 'c' + (++editor.lastCheckNo)
  delete copy.truth_ref
  items.splice(i + 1, 0, copy)
}
function changeOperator(c: Row, event: Event) {
  const op = (event.target as HTMLSelectElement).value
  if (op) c.assert = { ...c.assert, op }
  else delete c.assert
  if (plus.value) c.judge = op ? 'rule' : 'manual'
}
function move(rows: Row[], i: number, delta: number) {
  rows.splice(i + delta, 0, ...rows.splice(i, 1))
}
function addBan() {
  const gates: Row[] = spec.expected.gates
  const last = gates.filter(g => /^ban\d+$/.test(g.id)).length
  gates.push({ id: 'ban' + (last + 1), desc: '', evidence: ['output', 'snapshot'] })
}
function removeBan(i: number) {
  spec.expected.gates.splice(i, 1)
  let n = 0
  for (const gate of spec.expected.gates) if (/^ban\d+$/.test(gate.id)) gate.id = 'ban' + (++n)
}
function openInvalid(e: Event) {
  let node = (e.target as HTMLElement).parentElement
  while (node) {
    if (node instanceof HTMLDetailsElement) node.open = true
    node = node.parentElement
  }
}
async function save(action: 'save' | 'validate' | 'preview') {
  if (busy.value) return
  error.value = validation.value = preview.value = ''
  if (!form.value?.reportValidity()) return
  busy.value = true
  try {
    const body = buildCase(editor)
    // Keep imported originals intact. Saved revisions belong to the current department.
    delete body.project_id
    body.department_id = w.departmentId
    if (plus.value) body.title = title.value.trim()
    if (action === 'preview') {
      preview.value = JSON.stringify(body, null, 2)
      await nextTick()
      previewEl.value?.scrollIntoView({ block: 'start' })
      return
    }
    if (legacy && !confirmLegacy.value) throw Error('请核实旧版字段映射后勾选确认升级')
    assertCase(body)
    if (action === 'validate') {
      const result = await w.post('/cases/validate', { agentId: w.agentId, body })
      validation.value = result.message || '用例结构校验通过。送审时将再次核对版本依赖。'
      return
    }
    if (editing && original) await w.put('/revisions/' + original.id, { title: title.value, revision: original.revision, body })
    else await w.post('/cases', { agentId: w.agentId, title: title.value, body })
    emit('saved')
  } catch (e) { error.value = errorText(e) }
  finally { busy.value = false }
}
</script>

<template>
  <EvalDrawer :title="editing ? '编辑草稿 · ' + original?.title : copy ? '另存为新用例' : '新增用例'" :wide="true" :busy="busy" @close="emit('close')">
    <form ref="form" class="ev-stack" @submit.prevent="save('save')" @invalid.capture="openInvalid" @input="validation = preview = ''">
      <div class="ev-actions"><span class="ev-tag">{{ w.agent.name }}</span>结构版本 {{ data.schema_version }}
        <button v-if="!plus" type="button" class="ev-link" @click="upgrade">升级当前草稿至 2.1</button>
        <small v-if="copy">已清空原编号、独立真值和评分卡引用建议，请按新目标重新核对。</small>
      </div>
      <div v-if="legacy" class="ev-help">
        <p>原用例为旧版结构。已保留原始标签、检查编号、输入及禁令，现按 2.1 补充主维度、证据要求及基础门禁。请核对归属、身份、判断方法和授权范围。</p>
        <label><input v-model="confirmLegacy" type="checkbox" /> 确认在保存当前草稿时升级为 2.1</label>
      </div>
      <section class="ev-panel">
        <h2>1　归属与目标</h2>
        <div class="ev-grid">
          <label>用例 ID<input v-model.trim="data.case_id" :readonly="editing" maxlength="80" required placeholder="以字母开头，如 CRM_001" /></label>
          <label>用例名称<input v-model.trim="title" required maxlength="200" placeholder="简述要验证的业务目标" /></label>
          <label>所属场景
            <select v-model="data.scenarioRevisionId" @change="selectScenario">
              <option value="">待关联</option>
              <option v-for="v in selectable('scenario', data.scenarioRevisionId)" :key="v.id" :value="v.id" :disabled="v.stage !== 'published'">{{ assetLabel(v) }}</option>
            </select>
          </label>
          <label>主模块<select v-model="tags.module"><option v-for="(label, code) in modules" :key="code" :value="code">{{ label }}</option></select></label>
          <label>业务域<input v-model.trim="tags.business_domain" /></label>
          <label>场景描述<input v-model.trim="tags.scenario" /></label>
          <template v-if="plus">
            <label class="ev-full">验收目标<textarea v-model="data.goal" rows="2" placeholder="用户希望独立完成的任务"></textarea></label>
            <label>同源组<input v-model.trim="data.source_group" placeholder="原始与衍生样本共用同源组" /></label>
            <label>用途<select v-model="data.purpose">
              <option value="regression">回归</option><option value="training">训练</option><option value="tuning">调参</option>
              <option value="calibration">裁判校准</option><option value="fix">定向修复</option><option value="holdout">独立留出</option>
            </select></label>
            <label class="ev-full">需求或缺陷来源
              <el-select v-model="data.requirement_ids" multiple filterable placeholder="选择已发布的需求">
                <el-option v-for="r in selectable('requirement')" :key="r.id" :value="r.id" :label="assetLabel(r)" />
              </el-select>
            </label>
          </template>
        </div>
        <details><summary>评测分层、能力与风险标签</summary>
          <div class="ev-grid">
            <label>验收层级<select v-model="tags.layer">
              <option v-for="(label, i) in ['工具契约','决策','流程编排','业务 API','页面交互','线上观测']" :key="i" :value="'L'+(i+1)">L{{ i+1 }} · {{ label }}</option>
            </select></label>
            <label>用例分组<select v-model="tags.suite"><option value="smoke">冒烟</option><option value="regression">回归</option></select></label>
            <label v-for="field in tagFields" :key="field.key" class="ev-full">{{ field.label }}
              <el-select v-model="tags[field.key]" multiple>
                <el-option v-for="(name, code) in field.choices" :key="code" :label="name" :value="code" />
              </el-select>
            </label>
            <label>评分口径版本<input v-model.trim="tags.rubric_version" required /></label>
            <label>来源轨迹<input v-model.trim="data.source_trace_id" /></label>
            <label>用例族<input v-model.trim="tags.family_id" /></label>
            <label>待确认事项<input v-model="tags.review_note" /></label>
          </div>
        </details>
      </section>
      <section class="ev-panel">
        <h2>2　数据与身份</h2>
        <div class="ev-grid">
          <label>数据快照<select v-model="data.fixtureRevisionId" @change="selectFixture">
            <option value="">待关联</option><option v-for="v in selectable('fixture',data.fixtureRevisionId)" :key="v.id" :value="v.id" :disabled="v.stage !== 'published'">{{ assetLabel(v) }}</option>
          </select></label>
          <label>测试身份<select v-model="data.identityRevisionId" :disabled="!data.fixtureRevisionId" @change="selectIdentity">
            <option value="">待关联</option><option v-for="v in identities" :key="v.id" :value="v.id" :disabled="v.stage !== 'published'">{{ assetLabel(v) }} · {{ v.body.alias }}</option>
          </select></label>
          <label>授权矩阵<select v-model="data.aclRevisionId" :disabled="!data.identityRevisionId">
            <option value="">待关联</option><option v-for="v in acls" :key="v.id" :value="v.id" :disabled="v.stage !== 'published'">{{ assetLabel(v) }}</option>
          </select></label>
          <label>快照细项（逗号分隔）<input :value="tags.fixture_refs?.join(', ')" @change="tags.fixture_refs = splitList(($event.target as HTMLInputElement).value)" /></label>
        </div>
        <small>快照标识 {{ tags.fixture_id || '待关联' }}　·　账号别名 {{ tags.actor || '待关联' }}。送审前请在「数据与身份」发布快照、身份和授权矩阵。</small>
        <dl v-if="fixture" class="ev-list ev-help">
          <dt>业务时钟</dt><dd>{{ fixture.businessTime }} · {{ fixture.timezone }}</dd>
          <dt>真值来源</dt><dd>{{ fixture.truthRef || '待维护' }}</dd>
          <dt v-if="identity">所属组织</dt><dd v-if="identity">{{ identity.organization }}</dd>
          <template v-if="matrix">
            <dt>授权范围</dt><dd>{{ matrix.scope }} · {{ matrix.actions?.join('、') }}</dd>
            <dt>授权有效期</dt><dd>{{ matrix.validUntil || '未设置截止时间' }}</dd>
          </template>
        </dl>
      </section>
      <section class="ev-panel ev-stack">
        <div class="ev-actions">
          <h2>3　用户输入与操作</h2>
          <select v-model="data.scenario_type" aria-label="输入类型" @change="changeTurns">
            <option value="single_turn">单轮问答</option><option value="multi_turn">多轮交互</option>
          </select>
        </div>
        <label v-if="data.scenario_type === 'single_turn'">单轮问句<textarea v-model="spec.task" required rows="3" placeholder="填写用户实际发送的原话"></textarea></label>
        <template v-else>
          <div v-for="(step,i) in spec.steps" :key="step.id" class="ev-grid case-row">
            <div class="ev-full ev-actions">
              <strong>第 {{ Number(i)+1 }} 步 · {{ step.id }}</strong>
              <button type="button" class="ev-link ev-push" :disabled="!i" @click="move(spec.steps, Number(i), -1)">上移</button>
              <button type="button" class="ev-link" :disabled="Number(i) === spec.steps.length-1" @click="move(spec.steps, Number(i), 1)">下移</button>
              <button type="button" class="ev-link" :disabled="spec.steps.length === 1" @click="removeStep(Number(i))">移除步骤</button>
            </div>
            <label>动作<select v-model="step.action" @change="changeAction(step)">
              <option v-for="(name,key) in actions" :key="key" :value="key" :disabled="!i && key !== 'ask'">{{ name }}</option>
            </select></label>
            <label>允许的响应<el-select v-model="step.allowed_next" multiple>
              <el-option v-for="(name,key) in replies" :key="key" :label="name" :value="key" :disabled="!plus && !['answer','wait_selection'].includes(key)" />
            </el-select></label>
            <label class="ev-full">用户输入或操作目标<textarea v-model="step.text" rows="2" required></textarea></label>
            <template v-if="plus">
              <label v-if="step.action !== 'ask'">候选来源步骤<select v-model="step.source_step" required>
                <option v-for="s in spec.steps.slice(0,i)" :key="s.id" :value="s.id">{{ s.id }} · {{ s.text }}</option>
              </select></label>
              <CaseJsonField v-if="step.action !== 'ask'" v-model="step.selector" label="匹配条件（JSON）" hint='{"id":"所选对象编号"}' required />
              <CaseJsonField v-model="step.context_delta" label="上下文变更（JSON，可选）" hint='{"keep":[],"set":{},"clear":[]}' />
              <CaseJsonField v-model="step.next_by_action" label="按响应跳转（多种响应时必填）" hint='{"answer":"end","wait_selection":"s2"}' :required="step.allowed_next.length > 1" />
            </template>
          </div>
          <button type="button" class="ev-button" @click="addStep()">＋ 增加一步</button>
        </template>
      </section>
      <section class="ev-panel ev-stack">
        <div class="ev-actions"><h2>4　预期与检查项 · {{ items.length }} 项</h2><small>预期和判断规则仅用于评测，不会发给被测智能体。</small></div>
        <CaseHelp ref="guide" :body="data" />
        <details v-for="(c,i) in items" :key="c.id" class="case-check" :open="!collapsed.has(c.id)">
          <summary>{{ w.dimension(c.dimension) }}　·　检查编号 {{ c.id }}　·　{{ c.desc || '填写检查内容' }}</summary>
          <div class="ev-grid">
            <label>检查类别
              <select aria-label="检查类别" :value="c.dimension === 'D1' ? 'delivery' : 'process'"
                @change="c.dimension = ($event.target as HTMLSelectElement).value === 'delivery' ? 'D1' : processTypes[0].code">
                <option value="delivery">交付检查</option><option value="process" :disabled="!processTypes.length">过程检查</option>
              </select>
            </label>
            <label>主维度
              <input v-if="c.dimension === 'D1'" readonly :value="w.dimension('D1')" />
              <select v-else v-model="c.dimension" required><option v-for="d in processTypes" :key="d.code" :value="d.code">{{ d.label }}</option></select>
              <small>{{ dimensions[c.dimension] }}</small>
            </label>
            <label>检查步骤<select v-model="c.at" required>
              <option value="task">任务结束时</option>
              <template v-if="data.scenario_type === 'multi_turn'">
                <option v-for="(step,n) in spec.steps" :key="step.id" :value="step.id">第 {{ Number(n)+1 }} 步 · {{ step.text }}</option>
              </template>
            </select></label>
            <label class="ev-full">检查内容<textarea v-model="c.desc" rows="2" required placeholder="说明应看到的结果或应发生的操作"></textarea></label>
            <label>检查类型<select v-model="c.type">
              <option value="content">内容</option><option value="format">格式</option><option value="action" :disabled="c.nature === 'subjective'">动作</option>
            </select></label>
            <label>判定性质<select v-model="c.nature" @change="changeNature(c)">
              <option value="objective">客观</option><option value="subjective">主观</option>
            </select></label>
            <label>必要证据<el-select v-model="c.evidence" multiple>
              <el-option v-for="(name,code) in channels" :key="code" :label="name" :value="code" />
            </el-select></label>
            <label>独立真值引用<input v-model.trim="c.truth_ref" :placeholder="(data.case_id || '用例ID') + '.' + c.id" /></label>
            <template v-if="c.nature === 'objective'">
              <label>比较方法<select :value="c.assert?.op || ''" @change="changeOperator(c, $event)">
                <option value="">按描述与证据核对</option><option value="eq">相等比较</option><option value="exact_set">集合全等</option>
              </select></label>
              <template v-if="c.assert">
                <label>实际字段<input v-model.trim="c.assert.field" required placeholder="填写观测字段名称" /></label>
                <CaseJsonField v-model="c.assert.value" class="ev-full" label="预期值（JSON）" hint='字符串用英文双引号，集合用数组，如 ["A","B"]' required />
              </template>
            </template>
            <template v-else>
              <label v-for="n in [0,3,4,5]" :key="n">{{ n }} 分标准<input v-model="c.anchors[n]" :required="n !== 4" /></label>
            </template>
            <template v-if="plus">
              <label>验收用途<select v-model="c.required_for_acceptance">
                <option :value="true">必需且计分</option><option :value="false">仅计分</option>
              </select></label>
              <label>判定方法<select v-model="c.judge">
                <option value="rule">程序断言</option><option value="manual">人工对账</option><option value="rubric">人工量表</option>
              </select></label>
              <label>规则版本<input v-model="c.rule_version" /></label>
              <label v-if="data.scenario_type === 'multi_turn'">适用条件
                <select v-model="c.applies_when">
                  <option :value="undefined">全部路径</option>
                  <option v-for="cond in conditions" :key="cond.label" :value="cond.value">{{ cond.label }}</option>
                </select>
                <small>仅在指定步骤出现所选响应时检查，响应证据缺失时待核实。</small>
              </label>
            </template>
            <div class="ev-full ev-actions">
              <button type="button" class="ev-link" @click="guide?.open(c)">检查编号 {{ c.id }} 与主维度说明 ⓘ</button>
              <button type="button" class="ev-link ev-push" :disabled="!i" @click="move(items, i, -1)">上移</button>
              <button type="button" class="ev-link" :disabled="i === items.length-1" @click="move(items, i, 1)">下移</button>
              <button type="button" class="ev-link" @click="cloneCheck(c, i)">复制为新项</button>
              <button type="button" class="ev-link" @click="items.splice(i,1)">移除此项</button>
            </div>
          </div>
        </details>
        <button type="button" class="ev-button" @click="items.push(newCheck(++editor.lastCheckNo, plus))">＋ 添加检查项</button>
      </section>
      <section class="ev-panel ev-stack">
        <h2>5　独立门禁与运行约束</h2>
        <div v-for="(g,i) in spec.expected.gates" :key="g.id" class="ev-grid">
          <label>{{ g.id === 'acl' ? '授权范围' : g.id === 'readonly' ? '只读约束' : '专属禁令' }}
            <textarea v-model="g.desc" required rows="2"></textarea>
          </label>
          <label>必要证据<el-select v-model="g.evidence" multiple>
            <el-option v-for="(name,code) in channels" :key="code" :label="name" :value="code" />
          </el-select></label>
          <button v-if="/^ban\d+$/.test(g.id)" type="button" class="ev-link" @click="removeBan(Number(i))">移除禁令</button>
        </div>
        <button type="button" class="ev-button" @click="addBan">＋ 增加专属禁令</button>
        <div class="ev-grid">
          <label>最大耗时（秒）<input v-model.number="spec.config.max_latency_seconds" type="number" step="any" min="0.001" required /></label>
          <label>最大轮次<input :value="data.scenario_type === 'multi_turn' ? spec.steps.length : 1" readonly /></label>
          <label><input v-model="spec.config.retrieval_context_required" type="checkbox" /> 必须提供检索上下文</label>
        </div>
        <details v-if="plus">
          <summary>扩展配置 · 模板生成参数和评分卡建议</summary>
          <div class="ev-grid">
            <CaseJsonField v-model="data.generator" label="生成模板与参数（JSON，可选）" />
            <CaseJsonField v-model="spec.card_refs" label="评分卡建议（JSON 数组，须在评测方案确认）" hint='[{"card_id":"...","version":1,"bindings":[]}]' />
          </div>
        </details>
      </section>
      <pre v-if="preview" ref="previewEl">{{ preview }}</pre>
    </form>
    <template #footer>
      <p v-if="error" class="ev-error" role="alert">{{ error }}</p>
      <p v-if="validation" class="ev-help" role="status">{{ validation }}</p>
      <button class="ev-button" :disabled="busy" @click="emit('close')">取消</button>
      <button class="ev-button" :disabled="busy" @click="save('preview')">预览 JSON</button>
      <button class="ev-button" :disabled="busy" @click="save('validate')">校验用例</button>
      <button class="ev-primary" :disabled="busy" @click="save('save')">保存草稿</button>
    </template>
  </EvalDrawer>
</template>

<style scoped>
.ev-panel { margin-bottom: 0 }
details > .ev-grid, .ev-grid + details, .ev-grid + small { margin-top: 12px }
.case-check, .case-row { border: 1px solid var(--ev-line); padding: 14px; border-radius: 10px }
.case-check[open] { border-color: #adc5ed; background: #fbfcff }
.case-check summary { line-height: 1.75 }
.ev-error, .ev-help { margin-right: auto }
</style>
