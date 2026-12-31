<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute } from 'vue-router'
import { usePipelineDemo } from '../stores/pipelineDemo'
import {
  accept, addCheck, available, blockers, createPipeline, executionId, resolveCheck, sendBack, stages, start, submit,
  type Check, type Pipeline, type Rule,
} from '../pipeline'

const store = usePipelineDemo()
const route = useRoute()
const mine = computed(() => route.path === '/pipelines/mine')
const tasks = computed(() => store.runs.filter(task => !mine.value || task.mine))
const task = computed(() => tasks.value.find(t => t.id === store.selected) ?? tasks.value[0])
const query = ref('')
const matches = computed(() => tasks.value.filter(t =>
  [t.title, t.app, t.version, t.id].join(' ').toLowerCase().includes(query.value.trim().toLowerCase())))
const index = ref(task.value.current)
const stage = computed(() => stages[index.value])
const checks = computed(() => task.value.checks[index.value])
const remaining = computed(() => blockers(checks.value))
const required = computed(() => checks.value.filter(c => c.required).length)
const active = computed(() => index.value === task.value.current && !task.value.closed)
const editable = computed(() => active.value && !task.value.handoff)
const next = computed(() => stages[task.value.current + 1])
const dialog = ref<'' | 'create' | 'history' | 'extend' | 'result' | 'back' | 'reset'>('')
const step = ref(0)
const receiptId = ref('')
const check = computed(() => checks.value[step.value])
const evidence = ref('')
const target = ref(0)
const reason = ref('')
const draft = ref({ title: '', app: '', version: '' })
function newRule(): Rule {
  return { kind: '外部流程', title: '', target: '', required: true, criteria: '', trigger: '前置必检通过后' }
}
const rule = ref(newRule())
const valid = computed(() => rule.value.title.trim() && rule.value.criteria.trim() &&
  (rule.value.kind === '人工检查' || rule.value.target.trim()) &&
  !checks.value.some(c => c.title === rule.value.title.trim()))
const caption = computed(() => ({
  create: '新建流水线', history: '流转记录', extend: '添加检查点', back: '退回补充', reset: '重置演示',
  result: check.value?.kind === '人工检查' ? '人工检查' : '模拟外部回执',
  '': '',
})[dialog.value])

function status(t: Pipeline) {
  if (t.closed) return '已结束'
  if (t.handoff) return '待受理'
  return blockers(t.checks[t.current]).some(c => c.state === '未通过') ? '已阻断' : stages[t.current].name
}
function select(t: Pipeline) {
  store.selected = t.id
  index.value = t.current
}
function create() {
  const { title, app, version } = draft.value
  if (![title, app, version].every(s => s.trim())) return
  const run = createPipeline(store.nextId(), title.trim(), app.trim(), version.trim())
  store.runs.unshift(run)
  select(run)
  dialog.value = ''
  query.value = ''
  draft.value = { title: '', app: '', version: '' }
}
function extend() {
  if (!valid.value) return
  const { title, kind, criteria, target, trigger, required } = rule.value
  addCheck(task.value, index.value, {
    title: title.trim(), kind, criteria: criteria.trim(), required,
    target: kind === '人工检查' ? '' : target.trim(),
    trigger: kind === '人工检查' ? '手动发起' : trigger,
  })
  dialog.value = ''
}
function handle(c: Check, i: number) {
  if (c.kind !== '人工检查' && c.state !== '等待回执') {
    start(task.value, i)
    return
  }
  step.value = i
  receiptId.value = c.kind === '人工检查' ? '' : executionId(task.value, i)
  evidence.value = ''
  dialog.value = 'result'
}
function resolve(pass: boolean) {
  if (!pass && !evidence.value.trim()) return
  resolveCheck(task.value, step.value, pass, evidence.value.trim() || receiptId.value || '人工确认通过', receiptId.value)
  dialog.value = ''
}
function handBack() {
  if (!reason.value.trim()) return
  sendBack(task.value, target.value, reason.value)
  index.value = task.value.current
  dialog.value = ''
}
function actionName(c: Check) {
  if (c.kind === '人工检查') return c.state === '未通过' ? '重新检查' : '确认检查'
  if (c.state === '等待回执') return '模拟回执'
  if (c.state === '未通过') return '重新发起'
  return c.kind === '外部流程' ? '发起流程' : '运行工具'
}
</script>

<template>
  <header class="page-heading pipeline-heading">
    <div>
      <h1>{{ route.meta.title }} <span class="demo-label">交互演示</span></h1>
      <p>{{ mine ? '我参与的' : '团队全部' }} {{ tasks.length }} 条流水线。仅模拟流转与回执，刷新后重置。</p>
    </div>
    <div class="heading-actions">
      <el-button @click="dialog = 'reset'">重置演示</el-button>
      <el-button type="primary" @click="dialog = 'create'">＋ 新建流水线</el-button>
    </div>
  </header>

  <div class="pipeline-shell">
    <aside class="queue" aria-label="流水线列表">
      <input v-model="query" type="search" placeholder="搜索任务、应用或版本" aria-label="搜索流水线" />
      <div class="tasks">
        <button v-for="t in matches" :key="t.id" type="button" :aria-pressed="task.id === t.id" @click="select(t)">
          <span class="task-meta">{{ t.id }}
            <span class="badge" :data-state="status(t)">{{ status(t) }}</span>
          </span>
          <b>{{ t.title }}</b><small>{{ t.app }} · {{ t.version }}</small>
        </button>
        <p v-if="!matches.length" role="status">没有匹配的流水线</p>
      </div>
    </aside>
    <section class="run" aria-label="流水线详情">
      <header class="run-head">
        <div>
          <h2>{{ task.title }}</h2>
          <div class="meta">{{ task.id }} <i /> {{ task.app }} <i /> {{ task.version }}</div>
        </div>
        <button class="link" type="button" @click="dialog = 'history'">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true">
            <path d="M3 11a9 9 0 1 1 2 7M3 4v7h7M12 7v5l3 2" stroke-linecap="round" stroke-linejoin="round" />
          </svg>流转记录
        </button>
      </header>

      <nav class="stages" aria-label="流水线阶段">
        <button v-for="(s, i) in stages" :key="s.name" type="button" :aria-pressed="i === index"
          :aria-current="i === task.current && !task.closed ? 'step' : undefined"
          :class="{ done: i < task.current || task.closed, current: i === task.current && !task.closed }"
          @click="index = i">
          <span class="node">{{ i < task.current || task.closed ? '✓' : i + 1 }}</span>
          <b>{{ s.name }}</b>
          <small>{{ s.owner }}</small>
        </button>
      </nav>

      <div class="stage-head">
        <div>
          <h3>{{ stage.name }}<span class="counter">必检 {{ required - remaining.length }} / {{ required }}</span></h3>
          <p>{{ stage.goal }}</p>
        </div>
        <el-button v-if="index >= task.current && !task.handoff && !task.closed" plain type="primary"
          @click="rule = newRule(); dialog = 'extend'">＋ 接入流程或工具</el-button>
      </div>
      <ol class="checks">
        <li v-for="(c, i) in checks" :key="i" :data-state="c.state">
          <span class="check-icon" aria-hidden="true">{{ c.state === '已通过' ? '✓' : c.state === '未通过' ? '!' : i + 1 }}</span>
          <div class="check-body">
            <b>{{ c.title }}</b>
            <span class="kind">{{ c.kind }}</span><span v-if="!c.required" class="kind">选检</span>
            <p>{{ c.target ? c.target + ' · ' : '' }}{{ c.criteria }}
              <span v-if="c.evidence" class="evidence"> · {{ c.evidence }}</span>
              <span v-else-if="c.kind !== '人工检查' && c.state === '待处理'"> · {{ c.trigger === '手动发起' ? '手动发起' : '前置必检通过后自动发起' }}</span>
            </p>
          </div>
          <span class="result">{{ !available(checks, i) ? '待前置通过' : c.state }}</span>
          <div class="operation">
            <el-button v-if="editable && available(checks, i) && c.state !== '已通过'"
              type="primary" link @click="handle(c, i)">{{ actionName(c) }}</el-button>
          </div>
        </li>
      </ol>
      <footer aria-live="polite">
        <template v-if="task.closed"><span>流水线已归档，所有阶段只读。</span></template>
        <template v-else-if="!active">
          <span>{{ index < task.current ? '此阶段已完成' : '尚未流转到此阶段' }}</span>
          <el-button @click="index = task.current">返回当前阶段</el-button>
        </template>
        <template v-else>
          <span v-if="task.handoff">等待{{ next.owner }}受理，可模拟接收或退回。</span>
          <span v-else-if="remaining.length">待通过 {{ remaining.length }} 项必检，下一项为「{{ remaining[0].title }}」</span>
          <span v-else>全部必检已通过{{ checks.some(c => !c.required && ['待处理', '等待回执'].includes(c.state)) ? '，提交将跳过未完成的选检' : '' }}</span>
          <div class="heading-actions">
            <el-button v-if="task.current || task.handoff"
              @click="target = task.handoff ? task.current : task.current - 1; reason = ''; dialog = 'back'">退回补充</el-button>
            <el-button v-if="task.handoff" type="primary" @click="accept(task); index = task.current">模拟受理</el-button>
            <el-button v-else type="primary" :disabled="!!remaining.length" @click="submit(task)">
              {{ next ? '提交至' + next.name : '关闭流水线' }}
            </el-button>
          </div>
        </template>
      </footer>
    </section>
  </div>

  <el-dialog :model-value="!!dialog" :title="caption" width="510px" destroy-on-close
    :close-on-click-modal="false" @update:model-value="dialog = ''">
    <div v-if="dialog === 'history'" class="history">
      <div v-for="(event, i) in task.events" :key="i">
        <small>{{ event.time }} · {{ event.stage }}</small><p>{{ event.message }}</p>
      </div>
    </div>
    <div v-else-if="dialog === 'reset'">重置后，我的任务和团队任务中的演示变更都会清除。</div>
    <el-form v-else-if="dialog === 'create'" label-position="top" @submit.prevent="create">
      <el-form-item label="流水线名称"><el-input v-model="draft.title" maxlength="60" placeholder="例如，订单退款规则调整" /></el-form-item>
      <el-form-item label="所属应用"><el-input v-model="draft.app" maxlength="30" placeholder="输入应用名称" /></el-form-item>
      <el-form-item label="发布版本"><el-input v-model="draft.version" maxlength="24" placeholder="例如，v2.8.0" /></el-form-item>
      <p class="hint">从产品阶段开始，使用标准六阶段流程。可在各阶段追加检查点。</p>
    </el-form>
    <el-form v-else-if="dialog === 'extend'" label-position="top" @submit.prevent="extend">
      <el-form-item :label="stage.name + ' · 检查类型'">
        <el-radio-group v-model="rule.kind">
          <el-radio-button v-for="kind in ['外部流程','外部工具','人工检查']" :key="kind" :value="kind">{{ kind }}</el-radio-button>
        </el-radio-group>
      </el-form-item>
      <el-form-item label="检查点名称">
        <el-input v-model="rule.title" maxlength="36" placeholder="输入本阶段唯一的名称" />
      </el-form-item>
      <template v-if="rule.kind !== '人工检查'">
        <el-form-item :label="rule.kind === '外部流程' ? '流程标识' : '工具标识'">
          <el-input v-model="rule.target" maxlength="60" :placeholder="rule.kind === '外部流程' ? '例如，飞书审批 · 风险复核' : '例如，Jenkins · 接口回归'" />
        </el-form-item>
        <el-form-item label="触发方式">
          <el-radio-group v-model="rule.trigger">
            <el-radio-button value="前置必检通过后">前置必检通过后自动发起</el-radio-button>
            <el-radio-button value="手动发起">手动发起</el-radio-button>
          </el-radio-group>
        </el-form-item>
      </template>
      <el-form-item label="通过条件"><el-input v-model="rule.criteria" maxlength="100" placeholder="例如，所有审批人同意或核心用例全部通过" /></el-form-item>
      <el-checkbox v-model="rule.required">设为必检，未通过时阻止流转</el-checkbox>
      <p class="hint">检查点将追加到本阶段末尾。此处仅模拟接入，请勿填写密钥。</p>
    </el-form>
    <el-form v-else-if="dialog === 'result'" label-position="top" @submit.prevent>
      <b>{{ check.title }}</b>
      <p v-if="check.target" class="hint">{{ check.target }} · {{ task.version }} · {{ receiptId }}</p>
      <p class="hint">通过条件为{{ check.criteria }}。</p>
      <el-form-item label="结果说明或证据编号">
        <el-input v-model="evidence" type="textarea" :rows="3" maxlength="200" placeholder="未通过时必须填写原因，通过时可补充审批单号或报告编号" />
      </el-form-item>
    </el-form>
    <el-form v-else-if="dialog === 'back'" label-position="top" @submit.prevent="handBack">
      <el-form-item label="退回阶段">
        <el-select v-model="target">
          <el-option v-for="(s,i) in stages.slice(0,task.current + Number(task.handoff))" :key="s.name" :label="s.name" :value="i" />
        </el-select>
      </el-form-item>
      <el-form-item label="退回原因"><el-input v-model="reason" type="textarea" :rows="3" maxlength="200" placeholder="填写需补充的内容" /></el-form-item>
      <p class="hint">目标阶段及之后的检查需重新执行。原结果保留在流转记录中。</p>
    </el-form>
    <template #footer>
      <el-button @click="dialog = ''">{{ dialog === 'history' ? '关闭' : '取消' }}</el-button>
      <el-button v-if="dialog === 'reset'" type="primary" @click="store.reset(); index = task.current; query = ''; dialog = ''">确认重置</el-button>
      <el-button v-if="dialog === 'create'" type="primary" :disabled="!Object.values(draft).every(s => s.trim())" @click="create">创建</el-button>
      <el-button v-if="dialog === 'extend'" type="primary" :disabled="!valid" @click="extend">添加检查点</el-button>
      <el-button v-if="dialog === 'back'" type="primary" :disabled="!reason.trim()" @click="handBack">确认退回</el-button>
      <template v-if="dialog === 'result'">
        <el-button type="danger" plain :disabled="!evidence.trim()" @click="resolve(false)">未通过</el-button>
        <el-button type="primary" @click="resolve(true)">通过</el-button>
      </template>
    </template>
  </el-dialog>
</template>

<style scoped>
.pipeline-heading h1, .run-head, .stage-head, footer, .task-meta, .meta, h3, .link {
  display: flex; align-items: center; gap: 12px;
}
.pipeline-heading h1 { margin-bottom: 5px; }
.demo-label, .badge, .kind, .counter {
  display: inline-block; font-size: 12px; line-height: 1.6; font-weight: 500;
  border-radius: 5px; padding: 2px 8px; background: #edf3ff; color: #3157ae;
}
.demo-label { color: #805419; background: #fff4df; }
.pipeline-shell {
  display: grid; grid-template-columns: clamp(220px, 18vw, 304px) minmax(0, 1fr);
  border: 1px solid #dfe6f0; border-radius: 14px; overflow: hidden; font-size: 14px;
}
.queue { background: #f8fafd; padding: 16px 12px; border-right: 1px solid #e2e8f0; }
.queue input {
  border-radius: 8px; border: 1px solid #dbe3ee; color: #25416a;
  width: 100%; padding: 10px 12px; font-size: 13px; background: white;
}
.tasks { margin-top: 14px; display: grid; gap: 7px; max-height: 68vh; overflow: auto; }
.tasks button, .stages button, .link {
  background: transparent; border: 0; color: inherit; cursor: pointer; font: inherit;
}
.tasks button {
  width: 100%; text-align: left; padding: 13px; border-radius: 10px;
  border: 1px solid transparent; display: grid; gap: 9px; overflow-wrap: anywhere;
}
.tasks button:hover { background: #ecf1f8; }
.tasks button[aria-pressed="true"] { color: #1f438c; background: #eaf1ff; border-color: #aec7f9; }
.task-meta { font-size: 12px; font-variant-numeric: tabular-nums; color: #62728a; }
.badge { background: #e7edf7; color: #506078; }
[aria-pressed="true"] .badge { background: #fff; color: #3157ae; }
.tasks .badge[data-state="已阻断"] { color: #b43c32; background: #ffeae7; }
.tasks .badge[data-state="已结束"] { color: #08735d; background: #dcf5ed; }
.tasks .badge[data-state="待受理"] { color: #875305; background: #fff0d1; }
.run { min-width: 0; padding: clamp(16px, 1.85vw, 32px); overflow-wrap: anywhere; }
.run-head, .stage-head, footer, .task-meta { justify-content: space-between; }
.run-head h2 { font-size: 20px; margin-bottom: 7px; }
.meta { gap: 9px; font-size: 13px; flex-wrap: wrap; }
.meta i { width: 3px; height: 3px; background: #aebaca; border-radius: 50%; }
.link { color: #325cbc; gap: 6px; flex: none; padding: 5px 0; }
.link:hover { color: #183a83; }
.run .stages {
  display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 0;
  margin: 22px 0 26px; background: #f6f9fd; border-radius: 12px; padding: 14px 6px;
}
.stages button {
  position: relative; display: flex; flex-direction: column; align-items: center; gap: 5px;
  padding: 9px 0; border-radius: 9px; color: #616e82;
}
.stages button:hover, .stages button[aria-pressed="true"] { background: #e7effe; color: #234ba5; }
.node, .check-icon {
  display: grid; place-items: center; border-radius: 50%; background: #fff;
  color: #61728a; border: 1px solid #cad6e6; font-size: 13px; font-weight: 600;
}
.node { width: 30px; height: 30px; margin-bottom: 4px; }
.stages button:not(:last-child)::after {
  position: absolute; content: ""; top: 23px; height: 2px; left: calc(50% + 21px);
  width: calc(100% - 42px); background: #dce4ef; z-index: 1;
}
.stages .done:not(:last-child)::after { background: #73c5ab; }
.done .node, .checks li[data-state="已通过"] .check-icon { background: #def5ed; color: #067d60; border-color: transparent; }
.current .node { background: #365fc7; color: white; border-color: #365fc7; box-shadow: 0 0 0 4px #dbe6ff; }
.current b { color: #224fb8; }
.meta, small, .pipeline-shell p, footer, .history small, .hint { color: #62728a; line-height: 1.65; }
small { font-size: 12px; }
.pipeline-shell p { margin: 5px 0 0; font-size: 13px; }
h3 { font-size: 17px; margin: 0; }
.counter { border-radius: 12px; }
.checks { margin: 17px 0; padding: 0; list-style: none; }
.checks li {
  display: grid; grid-template-columns: 26px minmax(0, 1fr) 80px 72px; align-items: center;
  column-gap: 14px; padding: 15px 3px; border-top: 1px solid #ebeff5;
}
.check-icon { width: 25px; height: 25px; }
.kind { font-size: 11px; background: #f1f4f8; color: #596a80; padding: 1px 6px; margin-left: 8px; }
.operation, .result { text-align: right; }
.operation .el-button { padding: 0; font-size: 13px; }
.check-body p { font-size: 12px; }
.result { color: #6a798e; font-size: 12px; }
[data-state="已通过"] .result { color: #06775d; }
[data-state="等待回执"] .result { color: #9b5a0b; }
[data-state="等待回执"] .check-icon { color: #325cbc; background: #e7effe; border-color: transparent; }
[data-state="未通过"] :is(.result, .evidence, .check-icon) { color: #b33332; }
[data-state="未通过"] .check-icon { background: #ffeded; border-color: transparent; }
footer { background: #f5f8fc; border-radius: 10px; padding: 14px 16px; font-size: 13px; flex-wrap: wrap; }
.pipeline-shell :is(button, input):focus-visible { outline: 2px solid #3367d6; outline-offset: -2px; }
.history { border-left: 2px solid #e2eafa; margin: 4px 7px; }
.history div { position: relative; padding: 0 0 17px 20px; }
.history div::before { content: ""; position: absolute; top: 6px; left: -5px; width: 8px; height: 8px; background: #5983d4; border-radius: 50%; }
.history p { margin: 3px 0; line-height: 1.6; overflow-wrap: anywhere; }
.hint { margin: 6px 0 14px; overflow-wrap: anywhere; }
@media (max-width: 1150px) {
  .pipeline-shell { grid-template-columns: minmax(0,1fr); }
  .queue { padding: 12px; border: 0; border-bottom: 1px solid #e2e8f0; }
  .tasks { display: flex; margin-top: 10px; padding-bottom: 2px; }
  .tasks button { flex: 0 0 clamp(188px, 30%, 240px); background: #fff; gap: 4px; padding: 10px; }
  .tasks b { font-size: 13px; }
}
@media (max-width: 680px) {
  .pipeline-heading { align-items: flex-start; }
  .run-head h2 { font-size: 17px; }
  .run-head { align-items: flex-start; }
  .run { padding: 13px; }
  .run .stages { grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px 0; padding: 8px; margin: 15px 0; }
  .stages button:nth-child(3)::after { display: none; }
  .stages b { font-size: 13px; }
  .stage-head { flex-direction: column; align-items: flex-start; }
  .checks li { grid-template-columns: 24px minmax(0,1fr) auto; gap: 7px 9px; }
  .check-body { grid-column: 2 / -1; }
  .result { grid-column: 2; text-align: left; }
  .operation { grid-column: 3; }
  .kind { margin-left: 4px; }
  footer { padding: 12px; }
  footer .heading-actions { gap: 6px; flex-wrap: wrap; }
  footer .el-button { padding-inline: 10px; }
}
</style>
