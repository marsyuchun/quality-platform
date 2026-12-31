<script setup lang="ts">
import { ref } from 'vue'
import { time } from '../api/client'
import NavigationIcon from '../components/NavigationIcon.vue'
import { batchStates, errorText, useEvaluation, type Row } from './workspace'

const w = useEvaluation()
const stats = ref<Row>({}), coverage = ref<Row>(), batches = ref<Row[]>([]), loading = ref(false), failed = ref('')
const steps = [
  ['智能体管理','确认版本与接入方式','agents'],
  ['场景覆盖','核对业务范围','coverage'],
  ['用例中心','准备数据与预期','cases'],
  ['评测方案','绑定评估器与规则','score'],
  ['评测计划','预检、冻结并执行','plans'],
  ['发布验收','检查证据与门禁','release'],
]
const counts = [
  ['case','生效用例','cases'],['identity','测试身份','data'],['rule','部门评估器','evaluators'],['scheme','评测方案','score'],
]
const levels = [
  ['L1','组件契约','参数、返回结构和权限过滤','导入报告'],
  ['L2','单步决策','可选动作、意图与调用参数','导入样本'],
  ['L3','流程编排','节点顺序、依赖和会话状态','导入轨迹'],
  ['L4','业务接口','同会话请求、SSE、工具与审计','HTTP 主回归'],
  ['L5','页面交互','真实点击、卡片和追问事件','受控采集导入'],
  ['L6','线上观测','脱敏会话、失败样本和采样范围','后续开放'],
]
async function reload() {
  if (loading.value) return
  loading.value = true
  failed.value = ''
  try {
    const filters = { agentId: w.agentId, pageSize: 1 }
    const [summary, recent, assets, pending] = await Promise.all([
      w.get('/coverage'), w.get('/batches', { ...filters, pageSize: 5 }),
      Promise.all(counts.map(async ([key]) => [key, (await w.get(key === 'case' ? '/cases' : '/assets/' + key, { ...filters, stage: 'published' })).total])),
      w.get('/reviews', filters),
    ])
    stats.value = { ...Object.fromEntries(assets), pending: pending?.total, total: recent.total }
    coverage.value = summary
    batches.value = recent.items
  } catch (e) { failed.value = errorText(e) }
  finally { loading.value = false }
}
if (w.page === 'home') void reload()
</script>

<template>
  <section class="ev-panel">
    <div class="ev-toolbar">
      <h2>评测流程</h2>
      <span class="ev-tag">{{ w.agent.versionNo || '版本待维护' }}</span>
      <span :class="['ev-tag',w.agent.configured ? 'ok' : 'warn']">{{ w.agent.configured ? '环境已配置' : '环境待配置' }}</span>
      <button class="ev-link ev-push" @click="w.go('agents')">智能体档案</button>
    </div>
    <nav class="flow" aria-label="评测流程">
      <button v-for="[name,detail,page] in steps" :key="page" @click="w.go(page)">
        <span><NavigationIcon :name="name" /></span>
        <strong>{{ name }}</strong>
        <small>{{ detail }}</small>
      </button>
    </nav>
  </section>
  <section v-if="w.page === 'map'" class="ev-panel">
    <h2>分层取证</h2>
    <table class="ev-table">
      <thead><tr><th>取证层</th><th>评测对象</th><th>关键证据</th><th>接入方式</th></tr></thead>
      <tbody><tr v-for="row in levels" :key="row[0]"><td v-for="cell in row" :key="cell">{{ cell }}</td></tr></tbody>
    </table>
    <div class="ev-help">用例写明预期和证据。评估器定义判定方法，评分卡模板固定可复用规则。评测方案保存用例绑定和计分方式，执行批次保留当时的版本与判定依据。</div>
  </section>
  <p v-else-if="failed" class="ev-error" role="alert">{{ failed }}　<button class="ev-link" @click="reload">重新加载</button></p>
  <p v-else-if="!coverage" class="ev-empty">正在读取评测数据…</p>
  <template v-else>
    <div class="summary">
      <section class="ev-panel">
        <div class="ev-toolbar"><h2>已生效资产</h2><button class="ev-link ev-push" :disabled="loading" @click="reload">刷新</button></div>
        <div class="counts">
          <button v-for="[key,label,page] in counts" :key="key" @click="w.go(page)"><b>{{ stats[key] }}</b><small>{{ label }}</small></button>
        </div>
        <div class="ev-toolbar">
          <button class="ev-link" @click="w.go('coverage')">场景覆盖</button>
          <small>{{ coverage.covered }} / {{ coverage.total }} 个场景有生效用例</small>
        </div>
        <progress aria-label="场景覆盖" :value="coverage.covered" :max="coverage.total || 1"></progress>
      </section>
      <section class="ev-panel">
        <h2>待办事项</h2>
        <div class="tasks">
          <button v-if="!w.agent.versionNo" @click="w.go('agents',{tab:'version'})">补充当前智能体版本号<span>去维护</span></button>
          <button v-if="!w.agent.configured" @click="w.go('agents',{tab:'environment'})">检查接入环境<span>去配置</span></button>
          <button v-if="!coverage.total || coverage.total > coverage.covered" @click="w.go('coverage')">{{ !coverage.total ? '登记待验证的业务场景' : '未覆盖场景 ' + (coverage.total-coverage.covered) + ' 个' }}<span>去补齐</span></button>
          <button @click="w.go('review')">待复核检查项<span>{{ stats.pending }} 项</span></button>
          <button @click="w.go('plans')">评测计划<span>查看计划</span></button>
        </div>
      </section>
    </div>
    <section class="ev-panel">
      <div class="ev-toolbar"><h2>最近执行</h2><button class="ev-link ev-push" @click="w.go('runs')">全部记录（{{ stats.total }}）</button></div>
      <p v-if="!batches.length" class="ev-empty">尚无执行记录。方案与用例发布后，在评测计划中预检并冻结。</p>
      <table v-else class="ev-table">
        <thead><tr><th>计划</th><th>智能体版本</th><th>方式</th><th>任务数</th><th>状态</th><th>创建时间</th></tr></thead>
        <tbody><tr v-for="b in batches" :key="b.id">
          <td><button class="ev-link" @click="w.go('runs',{planId:b.planId})">{{ b.title }}</button></td>
          <td>{{ b.versionNo || '未知' }}</td><td>{{ b.modeLabel }}</td><td>{{ b.taskCount }}</td>
          <td><span class="ev-tag">{{ batchStates[b.state] || '待核对' }}</span></td><td>{{ time(b.createdAt) }}</td>
        </tr></tbody>
      </table>
    </section>
  </template>
</template>

<style scoped>
.flow, .summary, .counts { display: grid; gap: 12px; grid-template-columns: repeat(6,minmax(0,1fr)) }
.flow button,.counts button,.tasks button {
  display: grid; justify-items: start; gap: 4px; background: #f7faff; color: #233a61; border: 1px solid #e9effb;
  border-radius: 12px; padding: 14px; cursor: pointer; text-align: left;
}
.flow button:hover,.counts button:hover,.tasks button:hover { color: var(--ev-primary); background: #eff5ff; border-color: #adc7fe }
.flow span { display: inline-grid; place-items: center; width: 34px; height: 34px; margin-bottom: 6px; color: #2b5ac7; font-size: 20px; background: #e5efff; border-radius: 10px }
.flow .nav-icon { font-size: 20px }
.flow button:nth-child(3n+2) span { color: #047d7d; background:#dcf5f3 }
.flow button:nth-child(3n) span { color: #6c51bc; background:#eeeaff }
.summary { grid-template-columns: minmax(0,1.6fr) minmax(265px,1fr); gap: 18px; margin-bottom: 18px }
.summary section { margin: 0 }
.counts { grid-template-columns: repeat(4,minmax(0,1fr)); margin-bottom: 16px }
.counts b { font-size: 24px; font-weight: 600; font-variant-numeric: tabular-nums }
.tasks button { display: flex; justify-content: space-between; align-items: center; width: 100%; background: white; padding: 10px 4px; font-size: 13px; border-color: transparent; border-radius: 6px }
.tasks button span { color: var(--ev-primary) }
progress { width: 100%; height: 9px; accent-color: #315cdb }
@media(max-width:1160px){.flow{grid-template-columns:repeat(3,minmax(0,1fr))}.summary{grid-template-columns:1fr}}
@media(max-width:650px){.flow,.counts{grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}.flow button,.counts button{padding:10px}}
</style>
