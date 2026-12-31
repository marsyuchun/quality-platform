<script setup lang="ts">
import { onMounted, onScopeDispose, ref } from 'vue'
import { useRoute } from 'vue-router'
import { batchStates, useEvaluation, type Row } from './workspace'
import EvalDrawer from './EvalDrawer.vue'
import PlanForm from './PlanForm.vue'
import TrialReview from './TrialReview.vue'

const w = useEvaluation(), route = useRoute(), section=w.page
const page=ref(1), total=ref(0), size=20, rows=ref<Row[]>([]), loading=ref(true)
const version = ref(String(route.query.versionNo || '')), build = ref(String(route.query.versionRevisionId || ''))
const mode = ref(''), status=ref(''), planId=ref(String(route.query.planId||''))
const drawer=ref(''), detail=ref<Row>({}), current=ref<Row>({}), trial=ref<Row>(), focusId=ref(''), reason=ref('')
const compareId = ref(''), comparison=ref<Row>(), fixVersion=ref(''), trialId=ref('')
const report = section==='reports'||section==='release'
const path = section==='plans'?'/plans':section==='issues'?'/issues':section==='review'?'/reviews':report?'/reports':'/batches'
const labels: Record<string,string> = {...batchStates,draft:'草稿',open:'待处理',fixed:'待复验',closed:'已关闭',pending:'待证',blocked:'红线阻断',pass:'通过',fail:'未通过',unrun:'未跑'}
const description:Record<string,string> = {plans:'选择已发布方案和用例。先核对评测范围与版本，再冻结为独立批次。',runs:'每个批次单独记录评测方式、数据来源和智能体版本。',reports:'查看冻结范围内的首跑成绩，按任务回查检查结果与证据。',review:'核对单项判定与证据，改判建议需由另一位成员确认。',issues:'追踪修复和复验。关闭问题需要新版本的同用例在线首跑验证。',release:'核实当前版本、必测范围、证据和复核状态。签认不会自动上线。'}
const label=(v:string)=>labels[v]||'—'
const fmt=(v:number|null)=>v==null?'—':v.toFixed(2)
const time=(v:number)=>v?new Date(v).toLocaleString('zh-CN',{hour12:false}):'—'
const short=(id:string)=>id?.slice(0,8)
const actionTitle: Record<string,string> = {start:'确认启动批次',cancel:'取消批次',release:'签认评测报告',issue:'问题跟进',preflight:'预检评测计划',detail:'批次报告'}
let seq=0, timer:number|undefined, disposed=false
async function refresh() {
  const key=++seq
  loading.value=true
  window.clearTimeout(timer)
  await w.run(async()=>{
    const filters = section === 'plans' || section === 'issues' ? {} : {
      versionNo: version.value || undefined, versionRevisionId: build.value || undefined,
      mode: mode.value || undefined, state: status.value || undefined, planId: planId.value || undefined,
    }
    const data=await w.get(path,{agentId:w.agentId,page:page.value,pageSize:size,...filters})
    if(key!==seq||disposed)return
    rows.value=data.items;total.value=data.total
    if(rows.value.some(r=>r.state==='running'))timer=window.setTimeout(refresh,4000)
  })
  if(key===seq) loading.value=false
}
onMounted(refresh)
onScopeDispose(()=>{disposed=true;window.clearTimeout(timer)})
function search(){page.value=1;refresh()}
function reset(){planId.value='';version.value='';build.value='';mode.value='';status.value='';search()}
function show(type:string,r:Row){
  drawer.value=type;current.value=r;reason.value='';fixVersion.value='';trialId.value='';comparison.value=undefined
}
async function preflight(id:string){
  drawer.value=''
  await refresh()
  await w.run(async()=>{show('preflight',{id,...await w.post('/plans/'+id+'/preflight')})})
}
function freeze(){
  w.run(async()=>{
    const p=current.value
    await w.post('/plans/'+p.id+'/freeze',{manifestHash:p.manifestHash})
    await w.go('runs',{planId:p.id})
  },'已冻结，核对版本和来源后可启动')
}
async function openReport(id:string){
  await w.run(async()=>{
    detail.value=await w.get('/batches/'+id+'/report');show('detail',detail.value)
  })
}
async function inspect(id:string,focus?:string){
  await w.run(async()=>{trial.value=await w.get('/trials/'+id);focusId.value=focus||''})
}
async function updated(){
  trial.value=undefined
  if(drawer.value==='detail')await openReport(detail.value.id)
  await refresh()
}
function apply(action:string){
  const r=current.value
  w.run(async()=>{
    if(['cancel','release','fixed','open','closed'].includes(action)&&!reason.value.trim())throw new Error('请填写处理说明')
    if(action==='release')await w.post('/releases',{batchId:r.id,reason:reason.value,reportHash:r.reportHash})
    else if(drawer.value==='issue')await w.post('/issues/'+r.id+'/events',{revision:r.history.length,state:action,reason:reason.value,fixVersion:fixVersion.value,trialId:trialId.value})
    else await w.post('/batches/'+r.id+'/'+action,{manifestHash:r.manifestHash,reason:reason.value})
    drawer.value='';await refresh()
  },'操作已提交')
}
function saveAs(format:string){
  w.run(async()=>{
    const response=await w.post('/exports',{batchId:detail.value.id,format})
    const link=document.createElement('a')
    link.href=URL.createObjectURL(new Blob([response.content],{type:format==='csv'?'text/csv':'application/json'}))
    link.download='evaluation-'+detail.value.id+'.'+format
    link.click()
    window.setTimeout(()=>URL.revokeObjectURL(link.href),3000)
  })
}
</script>

<template>
  <section class="ev-panel">
    <div class="ev-toolbar">
      <p class="ev-help">{{description[section]}}</p>
      <button v-if="section==='plans'" class="ev-primary ev-push" :disabled="!w.dict('执行方式').some(i=>i.enabled)" @click="drawer='new'">＋ 新建评测计划</button>
      <button v-if="section==='review'" class="ev-button ev-push" @click="w.go('cases')">前往用例评审</button>
    </div>
    <div v-if="section==='runs'||report||section==='review'" class="ev-toolbar">
      <input v-model.trim="version" placeholder="智能体版本号" aria-label="智能体版本号" @input="build=''" @keyup.enter="search">
      <select v-model="mode" aria-label="执行方式"><option value="">全部执行方式</option>
        <option v-for="d in w.dict('执行方式')" :key="d.code" :value="d.code">{{d.label}}</option></select>
      <select v-model="status" aria-label="执行状态"><option value="">全部状态</option>
        <option v-for="s in ['frozen','running','waiting','paused','completed','error','cancelled']" :key="s" :value="s">{{label(s)}}</option></select>
      <span v-if="planId" class="ev-tag">计划 {{short(planId)}}</span>
      <button class="ev-button" @click="search">搜索</button><button class="ev-link" @click="reset">重置</button>
      <button class="ev-link ev-push" @click="refresh">刷新</button>
    </div>
    <p v-if="section==='plans' && !w.dict('执行方式').some(i=>i.enabled)" class="ev-help">
      暂无可用执行方式，请联系系统管理员在字典管理中启用。
    </p>
    <p v-if="!rows.length" class="ev-empty">{{loading?'正在加载…':'当前范围内暂无记录'}}</p>
    <div v-else class="ev-table"><table>
      <template v-if="section==='plans'">
        <thead><tr><th>计划名称</th><th>执行方式</th><th>用例数</th><th>创建时间</th><th>状态</th><th>操作</th></tr></thead>
        <tbody><tr v-for="r in rows" :key="r.id"><td>{{r.title}}</td><td>{{r.modeLabel}}</td><td>{{r.caseRevisionIds.length}}</td><td>{{time(r.createdAt)}}</td><td>{{label(r.stage)}}</td><td>
          <button v-if="r.stage==='frozen'" class="ev-link" @click="w.go('runs',{planId:r.id})">查看批次</button>
          <button v-else class="ev-link" @click="preflight(r.id)">预检</button></td></tr></tbody>
      </template>
      <template v-else-if="section==='issues'">
        <thead><tr><th>问题</th><th>用例 / 检查编号</th><th>智能体版本</th><th>责任人</th><th>状态</th><th>操作</th></tr></thead>
        <tbody><tr v-for="r in rows" :key="r.id"><td>{{r.title}}<small>{{r.reason}}</small></td><td>{{r.caseId}}<span> / {{r.checkId}}</span></td><td>{{r.versionNo||'未知'}}</td><td>{{r.owner}}</td><td>{{label(r.state)}}</td>
          <td class="ev-actions"><button class="ev-link" @click="inspect(r.trialId,r.checkId)">原始试验</button><button class="ev-link" @click="show('issue',r)">跟进</button></td></tr></tbody>
      </template>
      <template v-else-if="section==='review'">
        <thead><tr><th>批次 / 版本</th><th>任务</th><th>主维度</th><th>检查内容</th><th>待办原因</th><th>操作</th></tr></thead>
        <tbody><tr v-for="r in rows" :key="r.id+r.check.checkId"><td>{{r.title}}<small>{{short(r.batchId)}} · {{r.versionNo||'未知'}}</small></td><td>{{r.caseId}} · 第 {{r.caseVersion}} 版<small>第 {{r.trialNo}} 次试验</small></td><td>{{r.check.dimensionName}}</td><td>{{r.check.title}}</td><td>{{r.proposal?'待二审':r.check.reason}}</td>
          <td><button class="ev-link" @click="inspect(r.id,r.check.checkId)">去复核</button></td></tr></tbody>
      </template>
      <template v-else>
        <thead><tr><th>批次</th><th>智能体版本</th><th>执行方式</th><th>任务数</th><th>状态</th>
          <template v-if="report"><th>必测通过</th><th>质量分</th><th>判定</th></template><th>创建时间</th><th>操作</th></tr></thead>
        <tbody><tr v-for="r in rows" :key="r.id">
          <td><button class="ev-link" @click="openReport(r.id)">{{r.title}}</button><small :title="r.id">{{short(r.id)}}</small></td>
          <td>{{r.versionNo||'未知'}}<small>{{r.versionSource==='current'?'执行时快照':r.versionSource==='offline'?'导入记录':'来源批次'}}</small></td>
          <td>{{r.modeLabel}}</td><td>{{r.taskCount}}</td><td>{{label(r.state)}}</td>
          <template v-if="report"><td>{{r.passed}} / {{r.total}}</td><td>{{fmt(r.score)}}</td><td><span class="ev-tag" :class="r.verdict==='pass'?'ok':'warn'">{{label(r.verdict)}}</span><small v-if="section==='release'">{{r.signed?'已签认':r.blockers.length?'未满足条件':'可签认'}}</small></td></template>
          <td>{{time(r.createdAt)}}</td><td><div class="ev-actions">
            <button class="ev-link" @click="openReport(r.id)">详情</button>
            <template v-if="!report">
              <button v-if="['frozen','paused'].includes(r.state)" class="ev-link" @click="show('start',r)">启动</button>
              <button v-if="['frozen','paused','running','waiting'].includes(r.state)" class="ev-link" @click="show('cancel',r)">取消</button>
            </template>
            <button v-if="section==='release' && !r.signed" class="ev-link" :disabled="!!r.blockers.length" @click="show('release',r)">签认</button>
          </div></td>
        </tr></tbody>
      </template>
    </table></div>
    <div v-if="total>0" class="ev-actions page-control">
      共 {{total}} 条 <button class="ev-button" :disabled="page<=1" @click="page--;refresh()">上一页</button>
      {{page}} / {{Math.ceil(total/size)}} <button class="ev-button" :disabled="page*size>=total" @click="page++;refresh()">下一页</button>
    </div>
  </section>
  <PlanForm v-if="drawer==='new'" @close="drawer=''" @saved="preflight" />
  <TrialReview v-if="trial" :trial="trial" :focus-id="focusId" @close="trial=undefined" @saved="updated"/>
  <EvalDrawer v-else-if="drawer && drawer!=='new'" :title="actionTitle[drawer]" :wide="drawer==='detail'" @close="drawer=''">
    <template v-if="drawer==='preflight'">
      <p class="ev-help">{{current.ok?'预检通过，可冻结计划。冻结后仍需在执行记录中手动启动。':'预检未通过，请处理以下问题。'}}</p>
      <p v-for="b in current.blockers" :key="b" class="ev-error">{{b}}</p>
      <template v-if="current.ok"><h3>预计 {{current.estimatedTrials}} 次试验，拆分为 {{current.groups.length}} 个批次</h3><p v-for="(a,i) in current.groups" :key="i">版本 {{a.versionNo||'未知'}}　·　{{a.count}} 项任务</p></template>
    </template>
    <template v-else-if="drawer==='detail'">
      <div class="ev-actions"><h2>{{detail.title}} · {{detail.versionNo||'未知版本'}}</h2><span class="ev-tag">{{detail.modeLabel}}</span><span class="ev-tag">{{label(detail.verdict)}}</span>
        <button class="ev-link ev-push" @click="saveAs('json')">导出 JSON</button><button class="ev-link" @click="saveAs('csv')">导出 CSV</button>
      </div>
      <small>批次 ID　{{detail.id}}　｜　{{time(detail.startedAt)}} — {{time(detail.endedAt)}}</small>
      <div class="metrics"><span>质量分<b>{{fmt(detail.score)}}</b></span><span>必测通过<b>{{detail.passed}} / {{detail.total}}</b></span><span>证据完整<b>{{detail.completed}} / {{detail.total}}</b></span><span>耗时 P95<b>{{detail.p95Ms==null?'—':detail.p95Ms+' ms'}}</b></span></div>
      <small v-if="detail.mode==='online'">可计时的正常响应 {{detail.measured}} 次　｜　超过用例时限 {{detail.timedOut}} 次（不计入 P95）</small>
      <p class="ev-help">{{detail.signed?'已签认':detail.blockers.join('。')||'已满足签认前置条件'}}</p>
      <div class="ev-table"><table><thead><tr><th>用例</th><th>模块</th><th>试验</th><th>状态</th><th>质量分</th><th>结论</th><th>复核</th><th></th></tr></thead>
        <tbody><tr v-for="r in detail.trials" :key="r.id"><td>{{r.caseId}} · 第 {{r.caseVersion}} 版</td><td>{{r.module}}</td><td>{{r.required?'必测':'诊断'}} · 第 {{r.trialNo}} 次</td><td>{{label(r.state)}}</td><td>{{fmt(r.score)}}</td><td>{{label(r.verdict)}}</td><td>{{r.reviewState==='pending'?'待复核':'—'}}</td>
        <td><button class="ev-link" @click="inspect(r.id)">查看判据</button></td></tr></tbody></table></div>
      <details><summary>冻结范围与判分口径</summary><small>版本依据　{{detail.versionRevisionId || detail.source}}　｜　清单摘要　{{detail.manifestHash}}</small>
        <p v-for="(value,k) in detail.weights" :key="k">{{detail.dimensions[k]}}　{{value}}%</p></details>
      <div v-if="report" class="ev-actions"><select v-model="compareId"><option value="">选择本页其他批次作为基线</option><option v-for="a in rows.filter(a=>a.id!==detail.id)" :key="a.id" :value="a.id">{{a.title}} · {{short(a.id)}}</option></select>
        <button class="ev-button" :disabled="!compareId" @click="w.run(async()=>{comparison=await w.get('/comparisons',{baselineId:compareId,candidateId:detail.id})})">对比</button>
        <span v-if="comparison">{{comparison.comparable?'分差 '+fmt(comparison.delta):comparison.reasons.join('、')}}</span>
      </div>
    </template>
    <template v-else-if="drawer==='issue'">
      <h3>{{current.title}}</h3><p>{{current.reason}}</p>
      <p v-for="e in current.history" :key="e.id">{{time(e.createdAt)}}　{{label(e.state)}}<span>　{{e.detail.reason}}</span></p>
      <label>修复版本<input v-model="fixVersion"></label><label>新批次的复验试验 ID<input v-model="trialId"></label>
    </template>
    <template v-else>
      <h3>{{current.title}} · {{current.versionNo||'未知版本'}}</h3>
      <p class="ev-help">{{drawer==='start' ? (current.mode==='online'?'将向受控环境发送真实请求，请确认任务与授权范围。':'仅使用已有观测，不调用被测智能体。'):drawer==='release'?'签认后锁定本次报告和判定。此操作不会上线。':'取消后停止后续派发，已经发送的请求无法撤回。'}}</p>
      <p>{{current.modeLabel}}　·　{{current.taskCount}} 项任务</p>
    </template>
    <label v-if="['cancel','release','issue'].includes(drawer)">处理说明<textarea v-model="reason" rows="3"></textarea></label>
    <template #footer>
      <button class="ev-button" @click="drawer=''">返回</button>
      <button v-if="drawer==='preflight' && current.ok" class="ev-primary" @click="freeze">冻结计划</button>
      <template v-if="drawer==='issue'">
        <button class="ev-button" @click="apply('open')">重新打开</button><button class="ev-button" @click="apply('fixed')">标记待复验</button><button class="ev-primary" @click="apply('closed')">核实并关闭</button>
      </template>
      <button v-if="['start','cancel','release'].includes(drawer)" class="ev-primary" @click="apply(drawer)">确认</button>
    </template>
  </EvalDrawer>
</template>
<style scoped>
.page-control{justify-content:flex-end;margin-top:16px;color:var(--ev-muted)}
.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(135px,1fr));gap:12px}
.metrics span{border:1px solid var(--ev-line);border-radius:10px;padding:12px 16px;color:var(--ev-muted)}
.metrics b{display:block;font-size:22px;color:var(--ev-ink)}
textarea{width:100%}
</style>
