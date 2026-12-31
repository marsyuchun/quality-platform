<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import EvalDrawer from './EvalDrawer.vue'
import { useEvaluation, type Row, type Revision, errorText } from './workspace'
import { channels, dimensions } from './caseModel'
import { techniques, inputTypes, weights, newRule } from './scoreModel'

const props = defineProps<{ kind:string; current?: Revision; evaluators: Revision[]; prefill?: string }>()
const emit = defineEmits<{ close: []; saved: [item:Revision] }>()
const w = useEvaluation()
const title = ref(props.current?.title||''), busy=ref(false), failure=ref('')
const form = reactive<Row>(props.current ? JSON.parse(JSON.stringify(props.current.body))
  : props.kind==='scheme' ? { bindings:[], weights:{...weights}, gates:['acl','readonly'] }
  : props.kind==='scorecard' ? { rules:[newRule()], description:'' }
  : { method:'eq', output:'matched', description:'', anchors:{'0':'','3':'','5':''} })
const total=computed(()=>Object.values(form.weights||{}).reduce<number>((a,b)=>a+Number(b),0))
const labels: Record<string,string>={scheme:'评测方案',scorecard:'评分卡模板',rule:'评估器'}
const evaluator=(r:Row)=>props.evaluators.find(e=>e.id===r.evaluatorRevisionId)
function setRule(r:Row) {
  const ev=evaluator(r)?.body
  if (!ev) return
  r.output=ev.output
  r.required=true
  r.threshold=ev.method==='acl'?null:ev.method==='rubric'?4:100
  r.dimension=ev.method==='acl'?'D6':'D1'
  r.inputType=({acl:'boolean',rubric:'text',metric:'object',exact_set:'array'} as Row)[ev.method]||'string'
  r.evidence=ev.method==='acl'?['audit','identity','snapshot','output']:ev.method==='rubric'?['ui','snapshot','review']:['final','snapshot']
}
if (props.prefill && props.kind==='scorecard') {
  form.rules[0].evaluatorRevisionId=props.prefill
  setRule(form.rules[0])
}
async function save() {
  if (busy.value) return
  busy.value=true
  const data={agentId:w.agentId,title:title.value.trim(),body:form}
  try {
    const row=props.current?await w.put<Revision>('/revisions/'+props.current.id,{...data,revision:props.current.revision}):
      await w.post<Revision>('/assets/'+props.kind,data)
    emit('saved',row)
  } catch (e) { failure.value=errorText(e) } finally { busy.value=false }
}
</script>

<template>
  <EvalDrawer :title="(current?'编辑':'新增')+labels[kind]" :busy="busy" @close="emit('close')">
    <form class="ev-stack" id="score-edit" @submit.prevent="save">
      <label>{{ labels[kind] }}名称<input v-model.trim="title" required maxlength="120" placeholder="输入便于团队识别的名称"></label>
      <template v-if="kind==='rule'">
        <label>判定方法<select v-model="form.method" @change="form.output=techniques[form.method][1]">
          <option v-for="(info,key) in techniques" :key="key" :value="key">{{ info[0] }}</option>
        </select></label>
        <div class="ev-help">{{ techniques[form.method][3] }} 证据缺失时进入待证。</div>
        <label>输出标识<input v-model.trim="form.output" required maxlength="64"><small>方案中显示「{{ techniques[form.method][2] }}」，标识用于版本绑定。</small></label>
        <template v-if="form.method==='rubric'">
          <label v-for="n in ['0','3','5']" :key="n">{{ n }} 分标准<input v-model="form.anchors[n]" required></label>
        </template>
        <label>使用说明<textarea rows="3" v-model.trim="form.description" placeholder="说明适用业务、如何核对证据及常见误判"></textarea></label>
      </template>
      <template v-else-if="kind==='scorecard'">
        <div class="ev-help">模板在同一部门内复用。具体用例、步骤和取值字段在评测方案中绑定。</div>
        <label>适用说明<textarea rows="2" v-model.trim="form.description" placeholder="说明适用的业务场景与使用范围"></textarea></label>
        <div class="ev-empty" v-if="!evaluators.length">请先在评估器中发布需要的判定方法。</div>
        <section class="ev-panel ev-stack" v-for="(r,i) in (form.rules as Row[])" :key="i">
          <div class="ev-actions"><h3>规则 {{ i+1 }}</h3><button type="button" class="ev-link ev-push" v-if="form.rules.length>1" @click="form.rules.splice(i,1)">移除</button></div>
          <div class="ev-grid">
            <label>检查内容<input required v-model="r.title" placeholder="如 编号集合一致"></label>
            <label>规则标识<input required v-model.trim="r.ruleKey" placeholder="如 id_set" maxlength="80"></label>
            <label class="ev-full">已生效评估器<select required v-model="r.evaluatorRevisionId" @change="setRule(r)">
              <option value="" disabled>选择判定方法</option>
              <option v-for="e in evaluators" :key="e.id" :value="e.id">{{ e.title }} · 第 {{ e.versionNo }} 版 · {{ techniques[e.body.method][2] }}</option>
            </select></label>
            <label>主维度<select v-model="r.dimension" :disabled="evaluator(r)?.body.method==='acl'">
              <option v-for="d in (r.dimension==='D6'?['D6']:Object.keys(weights))" :key="d" :value="d">{{ w.dimension(d) }}</option>
            </select><small>{{ dimensions[r.dimension] }}</small></label>
            <label>预期和实际的输入类型<select required v-model="r.inputType"><option v-for="(v,k) in inputTypes" :key="k" :value="k">{{ v }}</option></select></label>
            <label v-if="r.dimension!=='D6'">合格线<input type="number" v-model.number="r.threshold" required min="0" :max="evaluator(r)?.body.method==='rubric'?5:100" :disabled="evaluator(r)?.body.method!=='rubric'"></label>
            <label><input type="checkbox" v-model="r.required" :disabled="r.dimension==='D6'"> 必需项，失败时阻断验收</label>
          </div>
          <div>必要证据<div class="ev-actions"><label v-for="(label,key) in channels" :key="key"><input type="checkbox" v-model="r.evidence" :value="key"> {{ label }}</label></div></div>
        </section>
        <button type="button" class="ev-button" @click="form.rules.push(newRule())">＋ 添加规则</button>
      </template>
      <template v-else>
        <div class="ev-help">保存方案草稿后，进入「用例绑定」选择生效的模板和用例。各维度内的检查等权计分，安全门禁独立核验。</div>
        <label v-for="(_,k) in weights" :key="k">{{ w.dimension(k) }}（%）
          <input type="number" v-model.number="form.weights[k]" required min="0" max="100">
          <small>{{ dimensions[k] }}</small>
        </label>
        <div :class="total===100?'ev-help':'ev-error'">权重合计 {{ total }}%。其余维度满分，工具实调为零分时，任务得 {{ 100-form.weights.D4 }} 分。必需项失败仍不通过。</div>
      </template>
      <p v-if="failure" role="alert" class="ev-error">{{ failure }}</p>
    </form>
    <template #footer><button class="ev-button" :disabled="busy" @click="emit('close')">取消</button>
      <button class="ev-primary" form="score-edit" :disabled="busy || (kind==='scheme'&&total!==100) || (kind==='scorecard'&&!evaluators.length)">保存草稿</button></template>
  </EvalDrawer>
</template>
