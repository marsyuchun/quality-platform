<script setup lang="ts">
import { computed, ref } from 'vue'
import { useEvaluation, type Row } from './workspace'
import EvalDrawer from './EvalDrawer.vue'

const props = defineProps<{ trial: Row; focusId?: string }>()
const emit = defineEmits<{ close: []; saved: [] }>()
const w = useEvaluation(), t = props.trial, j = t.judgements[0]
const canRerun = t.state === 'completed' && ['completed','error'].includes(t.batch.state)
const proposal = computed(() => j?.reviews.find((r: Row) => r.action==='review.propose' &&
  !j.reviews.some((d: Row) => d.parentId===r.id && ['review.reject','review.approve'].includes(d.action))))
const selected = ref(proposal.value?.detail.checkId || props.focusId || j?.checks[0]?.checkId)
const check = computed(() => j?.checks.find((x: Row) => x.checkId===selected.value))
const reason = ref(''), who = ref(''), missing = ref(''), raw = ref(3), passed = ref(true)
const op = ref('uphold'), title = ref(''), content = ref(''), supplement = ref(''), busy = ref(false)
const receipt = ref('')
async function readHandoff() {
  const attempt = t.attempts.find((a:Row) => a.state==='waiting')
  const proof = t.evidence.find((e:Row) => e.attemptId===attempt?.id)
  if (!attempt || !proof) throw new Error('无可用的受控交互记录')
  const original = (await w.get('/evidence/'+proof.id)).data
  if (!original.handoff) throw new Error('未取得有效交互凭据')
  receipt.value = original.handoff
  content.value = JSON.stringify(original.interrupts, null, 2)
}
const result = (s: string) => ({pass:'通过', pending:'待证', blocked:'红线阻断', fail:'未通过',skipped:'不适用'} as Record<string,string>)[s] || '未判'
const methods: Record<string,string> = {eq:'相等比较',exact_set:'集合全等',metric:'数值与单位',acl:'安全门禁',rubric:'人工量表',path:'响应路径核对',latency:'任务耗时核验'}
const actions: Record<string,string> = { answer:'作答',wait_selection:'等待选择',clarify:'澄清',refuse:'拒绝回答',recoverable_error:'可恢复错误' }
const operations: Record<string,string> = {'review.propose':'提交纠正','review.approve':'二审通过','review.reject':'二审驳回','review.rate':'人工判定','review.rescore':'申请重判','review.uphold':'维持原判','review.supplement':'待补证','issue.create':'转为问题'}
const context = () => ({trialId:t.id, judgementId:j?.id, revision:t.revision, evidenceHash:t.evidenceHash, reason:reason.value,
  evidenceIds:t.evidence.filter((e: Row)=>!e.expired).map((e: Row)=>e.id), checkId:check.value?.checkId, at:check.value?.at})
function submit(path:string, values:Row) {
  busy.value=true
  w.run(async()=>{
    if(!reason.value.trim()) throw new Error('请填写处理依据与理由')
    await w.post(path,{...context(), ...values})
    emit('saved')
  },'已记录处理结果').finally(()=>{busy.value=false})
}
function process() {
  if(op.value==='issue') submit('/issues',{title:title.value,owner:who.value})
  else if(op.value==='rerun') submit('/trials/'+t.id+'/rerun',{})
  else if(op.value==='evidence' || t.state==='waiting') {
    w.run(async()=>{
      const obj = {...JSON.parse(supplement.value),trialId:t.id}
      const canonical=(v:any):any=>Array.isArray(v)?v.map(canonical):v&&typeof v==='object'
        ? Object.fromEntries(Object.keys(v).sort().map(k=>[k,canonical(v[k])])) : v
      const hash=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(JSON.stringify(canonical(obj))))
      submit('/trials/'+t.id+(t.state==='waiting'?'/resume':'/evidence'),{observation:obj,token:receipt.value||undefined,
        contentHash:Array.from(new Uint8Array(hash),n=>n.toString(16).padStart(2,'0')).join('')})
    })
  } else submit('/judgements/'+j.id+'/reviews',{action:op.value, raw:raw.value, passed:passed.value, assignee:who.value, missing:missing.value})
}
</script>
<template>
  <EvalDrawer :title="'试验详情 · '+t.caseId+' 第 '+t.caseVersion+' 版'" wide :busy="busy" @close="emit('close')">
    <div class="ev-actions"><span class="ev-tag">{{t.batch.title}}</span> 智能体版本 {{t.batch.versionNo || '未知'}} · 第 {{t.trialNo}} 次 · {{ t.required?'必测':'诊断复跑' }} · {{result(t.verdict)}}　{{t.score == null?'暂不出分':t.score.toFixed(2)+' 分'}}</div>
    <small>试验 ID　{{t.id}}　｜　身份版本　{{t.identityRevisionId}}</small>
    <div v-if="t.attempts.length" class="ev-table"><table><thead><tr><th>步骤</th><th>调用尝试 ID</th><th>会话</th><th>请求 ID</th><th>耗时（毫秒）</th><th>受理情况</th></tr></thead><tbody>
      <tr v-for="a in t.attempts" :key="a.id"><td>{{a.step}}</td><td>{{a.id}}</td><td>{{a.conversationId}}</td><td>{{a.requestId}}</td><td>{{a.elapsedMs??'—'}}</td><td>{{a.state==='completed'?'完成':a.state==='error'?'上游失败':a.state==='waiting'?'等待交互':'待核对'}}</td></tr>
    </tbody></table></div>
    <template v-if="!j">
      <p class="ev-help">{{t.state==='error'?'执行异常，先核对上游受理情况，避免重复请求。':t.state==='waiting'?'等待授权交互。未核实真实候选和会话凭据前不继续请求。':'尚未产生判定。'}}</p>
      <template v-if="t.state==='waiting'">
        <button class="ev-button" @click="w.run(readHandoff)">核对中断候选</button>
        <template v-if="receipt">
          <pre>{{content}}</pre>
          <p>仅受理同一会话、同一尝试下受控采集端的真实回执。平台不会代为猜测选择。凭据一次有效，15 分钟内提交。</p>
          <small>回执须含 attemptId、conversationId、parentRequestId、requestId、at、selectedId、outcome、channels、observed，以及独立核实的 gates。请勿填写账号凭据。</small>
          <label>采集端回执 JSON<textarea v-model="supplement" rows="5" placeholder="elapsedMs 填实际续接请求耗时（毫秒），不含等待用户时间"></textarea></label>
          <label>核实依据<textarea v-model="reason" rows="2"></textarea></label>
        </template>
      </template>
    </template>
    <template v-else>
      <div class="ev-table"><table><thead><tr><th>检查编号</th><th>主维度</th><th>检查内容</th><th>预期</th><th>实际</th><th>判定</th><th>得分</th></tr></thead>
        <tbody><tr v-for="r in j.checks" :key="r.checkId" :class="{chosen:r.checkId===selected}">
          <td><button class="ev-link" :disabled="!!proposal" @click="selected=r.checkId">{{r.checkId}}</button></td>
          <td>{{r.dimensionName}}</td><td>{{r.title}}</td><td>{{r.expected??'—'}}</td><td>{{r.actual??'—'}}</td><td>{{result(r.verdict)}}</td><td>{{r.score??'—'}}</td></tr></tbody>
      </table></div>
      <section v-if="check" class="ev-panel">
        <h3>判定依据 · {{check.checkId}}</h3>
        <p>{{check.at==='task'?'任务结束时':check.at}}　{{methods[check.method]}}　{{check.reason}}</p>
        <small v-if="check.appliesWhen">仅在 {{check.appliesWhen.step}} 响应为「{{actions[check.appliesWhen.action]}}」时检查</small>
        <small>证据要求　{{check.evidence.join('、')}}　{{check.reviewerId?'评审责任人 '+check.reviewerId:''}}</small>
        <small v-if="check.missing.length">仍缺少　{{check.missing.join('、')}}</small>
        <details><summary>评分卡与判定来源</summary><pre>{{JSON.stringify(check,null,2)}}</pre></details>
      </section>
      <details><summary>证据索引 · {{t.evidence.length}} 份</summary>
        <div v-for="e in t.evidence" :key="e.id" class="ev-actions">
          {{e.channels.join('、')}} · {{e.id}}
          <button v-if="!e.expired" class="ev-link" @click="w.run(async()=>{content=JSON.stringify((await w.get('/evidence/'+e.id)).data,null,2)})">核对原文</button>
          <small v-else>已过期</small>
        </div><pre v-if="content">{{content}}</pre>
      </details>
      <details><summary>历史判定与复核 · {{t.judgements.length}} 轮</summary>
        <div v-for="m in t.judgements" :key="m.id" class="ev-panel">
          第 {{m.number}} 轮　{{result(m.verdict)}}　{{m.score??'—'}}　{{new Date(m.createdAt).toLocaleString()}}
          <p v-for="r in m.reviews" :key="r.id">{{operations[r.action] || r.action}}<span v-if="r.detail?.reason"> · {{r.detail.reason}}</span></p>
        </div>
      </details>
      <template v-if="check && check.verdict!=='skipped'">
        <div v-if="proposal" class="ev-help">待另一位成员确认 · {{proposal.detail.reason}}。建议改为{{result(proposal.detail.suggested.verdict)}}，预计任务分 {{proposal.detail.proposedScore??'待证'}}。</div>
        <div v-else class="ev-grid">
          <label>当前检查项<select v-model="selected"><option v-for="c in j.checks" :key="c.checkId" :value="c.checkId">{{c.checkId}} · {{c.title}}</option></select></label>
          <label>处理方式<select v-model="op">
            <option value="uphold">维持原判</option><option v-if="check.method==='rubric' && check.passed==null" value="rate">首次人工判定</option>
            <option v-if="!['path','latency','acl'].includes(check.method)" value="correct">纠正判定，提交二审</option><option value="supplement">待补证</option><option value="rescore">申请重判</option><option value="issue">转为回归问题</option>
            <option value="evidence">追加证据</option>
            <option v-if="canRerun" value="rerun">{{ t.batch.mode==='online' ? '在线诊断复跑' : '诊断复跑（使用已有证据）' }}</option>
          </select></label>
          <label v-if="op==='issue'">问题标题<input v-model="title"></label>
          <label v-if="op==='issue'||op==='supplement'">责任人<input v-model="who"></label>
          <label v-if="op==='supplement'">缺少的证据<input v-model="missing"></label>
          <template v-if="op==='rate'||op==='correct'">
            <label v-if="check.method==='rubric'">量表原分（0～5）<input v-model.number="raw" type="number" min="0" max="5"></label>
            <label v-else>建议结论<select v-model="passed"><option :value="true">通过</option><option :value="false">未通过</option></select></label>
          </template>
          <label v-if="op==='evidence'" class="ev-full">同一试验追加观测 JSON<textarea v-model="supplement" rows="4" placeholder="填写 channels、observed 和 gates，在线还需核对 attemptId、at、conversationId 和 requestId"></textarea></label>
        </div>
        <label>核实依据与处理理由<textarea v-model="reason" rows="3" placeholder="核对本次试验的证据后说明处理理由。证据不足请转补证。"></textarea></label>
      </template>
    </template>
    <template #footer>
      <button class="ev-button" @click="emit('close')">返回</button>
      <button v-if="receipt" class="ev-primary" :disabled="busy" @click="process">核对并提交回执</button>
      <template v-if="proposal">
        <button v-if="w.userId!==proposal.userId" class="ev-button" @click="submit('/reviews/'+proposal.id+'/decision',{approve:false})">二审驳回</button>
        <button v-if="w.userId!==proposal.userId" class="ev-primary" @click="submit('/reviews/'+proposal.id+'/decision',{approve:true})">二审确认</button>
      </template>
      <button v-else-if="j && check && check.verdict!=='skipped'" class="ev-primary" :disabled="busy" @click="process">{{op==='rerun' ? (t.batch.mode==='online'?'确认发起真实复跑':'确认诊断复跑') : '提交处理'}}</button>
    </template>
  </EvalDrawer>
</template>
<style scoped>.chosen{background:#f1f6ff}textarea{width:100%}</style>
