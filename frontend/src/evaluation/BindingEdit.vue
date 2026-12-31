<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useEvaluation, errorText, type Row, type Revision } from './workspace'
import { evidenceText, explainBinding, techniques } from './scoreModel'
import EvalDrawer from './EvalDrawer.vue'

const props=defineProps<{ scheme:Revision; index:Map<string,Revision>; cases:Revision[]; cards:Revision[]; binding?:Row; cardId?:string; caseId?:string }>()
const emit=defineEmits<{ close:[]; saved:[item:Revision] }>()
const w=useEvaluation(), busy=ref(false), problem=ref(''), pending=ref(false)
const cid=ref(props.binding?.caseRevisionId||props.caseId||props.cases[0]?.id||'')
const tid=ref(props.binding?.cardRevisionId||props.cardId||props.cards[0]?.id||'')
const matches=ref<Row[]>([]), pos=ref(-1), replace=ref(false)
const selection=computed<Row|undefined>(()=>matches.value[pos.value]?.binding)
const value=computed(()=>selection.value?explainBinding(selection.value,props.index):undefined)
const prior=computed(()=>props.scheme.body.bindings.findIndex((old:Row)=>old.caseRevisionId===cid.value&&old.checkId===selection.value?.checkId))
let request=0
watch([cid,tid],async()=>{
  const seq=++request
  pos.value=-1; matches.value=[]; problem.value=''
  if (!cid.value||!tid.value) return
  pending.value=true
  try {
    const r = await w.post('/schemes/'+props.scheme.id+'/bindings/preview',{
      revision:props.scheme.revision,caseRevisionIds:[cid.value],cardRevisionIds:[tid.value]})
    if(seq!==request) return
    matches.value=r.items
    const desired=matches.value.findIndex(m=>m.status!=='incompatible'&&m.binding.checkId===props.binding?.checkId&&m.binding.ruleKey===props.binding?.ruleKey)
    const free=matches.value.findIndex(m=>m.status==='match')
    pos.value=desired!==-1?desired:free!==-1?free:matches.value.findIndex(m=>m.status!=='incompatible')
  } catch(e) { if(seq===request) problem.value=errorText(e) }
  finally { if(seq===request) pending.value=false }
},{immediate:true})
watch(selection,b=>{
  replace.value=false
  if(b && prior.value>=0) {
    const prev=props.scheme.body.bindings[prior.value]
    if(prev.cardRevisionId===b.cardRevisionId&&prev.ruleKey===b.ruleKey)
      Object.assign(b,JSON.parse(JSON.stringify(prev)))
  }
})
async function save(){
  if(!selection.value||busy.value||pending.value) return
  busy.value=true
  try {
    const bindings=[...props.scheme.body.bindings]
    if(prior.value<0) bindings.push(selection.value)
    else if(replace.value) bindings[prior.value]=selection.value
    else throw new Error('请确认是否替换已有绑定')
    emit('saved',await w.put<Revision>('/revisions/'+props.scheme.id,{
      revision:props.scheme.revision,body:{...props.scheme.body,bindings}}))
  } catch(e) {problem.value=errorText(e)} finally {busy.value=false}
}
</script>
<template>
  <EvalDrawer title="用例绑定" :busy="busy" @close="emit('close')">
    <div class="ev-help">绑定只保存到「{{ scheme.title }}」第 {{ scheme.versionNo }} 版草稿。其他方案和历史批次保持原样。</div>
    <form class="ev-stack" id="mapping" @submit.prevent="save">
      <label>用例与版本<select v-model="cid" :disabled="!!binding" required>
        <option v-for="c in cases" :key="c.id" :value="c.id">{{ c.title }}（{{ c.body.case_id }} · 第 {{ c.versionNo }} 版）</option>
      </select></label>
      <label>评分卡模板<select v-model="tid" required><option v-for="c in cards" :key="c.id" :value="c.id">{{ c.title }} · 第 {{ c.versionNo }} 版</option></select></label>
      <p v-if="!cases.length||!cards.length" class="ev-help">需要至少一条生效用例和一张生效评分卡模板。</p>
      <p v-else-if="pending">正在核对检查项与评分规则…</p>
      <label v-else>检查内容及模板规则<select v-model="pos" required>
        <option v-for="(m,i) in matches" :key="i" :value="i" :disabled="m.status==='incompatible'">
          {{m.binding.checkId}} · {{ m.title }} / {{ explainBinding(m.binding,index).rule?.title }} {{m.reason}}
        </option>
      </select></label>
      <p class="ev-error" v-if="matches.length&&!selection">主维度、证据、判定方法或验收要求不兼容。请选择其他模板。</p>
      <template v-if="selection && value?.rule && value.evaluator">
        <dl class="ev-list">
          <dt>检查步骤</dt><dd>{{value.at}}</dd><dt>检查内容</dt><dd>{{value.point?.desc}}</dd>
          <dt>主维度</dt><dd>{{w.dimension(value.rule.dimension)}}</dd>
          <dt>判定方法</dt><dd>{{techniques[value.evaluator.body.method][3]}}</dd>
          <dt>必要证据</dt><dd>{{evidenceText(value.rule.evidence)}}</dd>
        </dl>
        <label>预期来源<select v-model="selection.inputMap.expected">
          <option value="assert.value">用例预期 · {{value.expected}}</option>
          <option value="fixture.truth" v-if="selection.inputMap.expected==='assert.value'">独立快照字段</option>
          <option v-else :value="selection.inputMap.expected">独立快照字段</option>
        </select></label>
        <label v-if="selection.inputMap.expected!=='assert.value'">快照路径<input required v-model.trim="selection.inputMap.expected" placeholder="fixture.truth"></label>
        <label>实际取值字段<input required v-model.trim="selection.inputMap.actual" placeholder="执行时采集的字段，如 final_count"><small>仅核对同次试验的指定观测，必要证据缺失时等待补证。</small></label>
        <label v-if="value.evaluator.body.method==='rubric'">评审责任人账号 ID<input required v-model="selection.reviewerId">
          <small>记录评审分工。同部门成员均可完成首次评分。</small>
        </label>
        <label v-if="prior>=0"><input type="checkbox" v-model="replace" required> 该项已有判定来源，确认仅在当前草稿替换</label>
      </template>
      <p v-if="problem" role="alert" class="ev-error">{{problem}}</p>
    </form>
    <template #footer><button class="ev-button" @click="emit('close')">取消</button>
      <button form="mapping" class="ev-primary" :disabled="!selection || pending || busy">保存方案草稿</button>
    </template>
  </EvalDrawer>
</template>
