<script setup lang="ts">
import { computed, ref, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { stageLabel, useEvaluation, type Revision, type Row, errorText } from './workspace'
import EvalDrawer from './EvalDrawer.vue'
import ScoreEdit from './ScoreEdit.vue'
import BindingEdit from './BindingEdit.vue'
import { evidenceText, explainBinding, techniques, parseExample, verdicts, inputTypes } from './scoreModel'
import { dimensions } from './caseModel'

const w=useEvaluation(), query=useRoute().query
const evaluators=w.page==='evaluators'
const records=ref<Record<string,Revision[]>>({rule:[],scorecard:[],scheme:[],case:[]})
const tab=ref('用例绑定'), drawer=ref(''), current=ref<Revision>(), editing=ref(''), seed=ref(''), busy=ref(false)
const selected=ref(String(query.schemeRevisionId||'')), keyword=ref(''), state=ref(''), failure=ref('')
const comment=ref(''), intent=ref(''), binding=ref<Row>(), expected=ref(''), observed=ref(''), score=ref(3), result=ref<Row>()
const plans=computed(()=>records.value.scheme), scheme=computed(()=>plans.value.find(s=>s.id===selected.value))
const kind=computed(()=>evaluators?'rule':tab.value==='模板库'?'scorecard':'scheme')
const names:Row={rule:'评估器',scorecard:'评分卡模板',scheme:'评测方案'}
const index=computed(()=>new Map(Object.values(records.value).flat().map(v=>[v.id,v])))
const listed=computed(()=>records.value[kind.value].filter(v=>(!state.value||v.stage===state.value)&&v.title.toLowerCase().includes(keyword.value.trim().toLowerCase())))
const active=(k:string)=>records.value[k].filter(v=>v.stage==='published')
const links=computed<Row[]>(()=>scheme.value?.body.bindings.map((b:Row)=>({...explainBinding(b,index.value),b}))||[])
const focus=computed(()=>binding.value?explainBinding(binding.value,index.value):undefined)
const editable=computed(()=>scheme.value?.stage==='draft')
const allowed: Record<string,string>={submit:'提交评审',review:'评审通过',reject:'驳回',publish:'发布',derive:'修订版本',retire:'停用'}
const chosenCase=String(query.caseRevisionId||'')
const cardRefs=(id:string)=>plans.value.flatMap(s=>s.body.bindings.filter((b:Row)=>b.cardRevisionId===id).map((b:Row)=>({s,b,...explainBinding(b,index.value)})))
function actions(v:Revision) {
  if(v.stage==='draft')return ['submit']
  if(v.stage==='review')return ['review','reject']
  if(v.stage==='approved')return ['publish']
  if(v.stage==='published')return ['derive','retire']
  return []
}
async function load(first=false){
  failure.value=''
  try{
    const kinds=evaluators?['rule','scorecard']:['rule','scorecard','scheme','case']
    const data=await Promise.all(kinds.map(k=>w.assets(k)))
    kinds.forEach((k,i)=>records.value[k]=data[i])
    if (!scheme.value) selected.value=plans.value[0]?.id||''
    if(first&&chosenCase){
      const target=links.value.find(x=>x.b.caseRevisionId===chosenCase&&x.b.checkId===query.checkId)
      if(target)showLink(target.b)
    }
  }catch(e){failure.value=errorText(e)}
}
onMounted(()=>load(true))
function open(name:string,v?:Revision) {
  current.value=v; drawer.value=name; result.value=undefined; comment.value=''; binding.value=undefined; seed.value=''
}
function edit(k:string,v?:Revision,prefill=''){open('edit',v);editing.value=k;seed.value=prefill}
function showLink(b:Row){open('link');binding.value=b}
function map(b?:Row,cardId=''){open('map');binding.value=b;seed.value=cardId}
async function saved(v:Revision){
  drawer.value=''
  if(v.kind==='scheme'){selected.value=v.id;tab.value='用例绑定'}
  if(evaluators&&v.kind==='scorecard'){await w.go('score',{tab:'cards'});return}
  await load()
  if(v.kind==='rule'&&v.stage==='draft')trial(v)
}
function trial(v:Revision){
  open('trial',v);expected.value='';observed.value='';score.value=3
}
async function calculate(){
  const v=current.value!
  busy.value=true
  result.value=await w.run(()=>w.post('/trials/preview',{evaluatorRevisionId:v.id,
      expected:parseExample(expected.value),actual:parseExample(observed.value),raw:score.value,reason:comment.value}))
  busy.value=false
}
async function ask(v:Revision,action=''){
  const row=await w.run(()=>w.get<Revision>('/revisions/'+v.id))
  if(row){intent.value=action;open(action?'transition':'detail',row)}
}
async function change(){
  const row=current.value!, act=intent.value
  busy.value=true
  const updated=await w.run(()=>w.post<Revision>('/revisions/'+row.id+'/'+(act==='reject'?'review':act),{
    revision:row.revision,contentHash:row.contentHash,approve:act!=='reject',comment:comment.value
  }),allowed[act]+'成功')
  busy.value=false
  if(updated)await saved(updated)
}
async function removeBinding(){
  const s=scheme.value
  if(!s||!binding.value||!editable.value)return
  const left=s.body.bindings.filter((b:Row)=>b!==binding.value)
  const updated=await w.run(()=>w.put<Revision>('/revisions/'+s.id,{revision:s.revision,body:{...s.body,bindings:left}}),'已移除草稿绑定')
  if(updated)await saved(updated)
}
if(query.tab==='cards')tab.value='模板库'
</script>

<template>
  <p v-if="failure" class="ev-error">{{ failure }} <button class="ev-link" @click="load()">重试</button></p>
  <template v-if="!evaluators">
    <div class="ev-toolbar">
      <label>当前方案
        <select v-model="selected" style="width:auto;max-width:100%">
          <option v-if="!plans.length" value="">暂无方案</option>
          <option v-for="s in plans" :key="s.id" :value="s.id">{{ s.title }} · 第 {{ s.versionNo }} 版 · {{stageLabel(s.stage)}}</option>
        </select>
      </label>
      <button class="ev-link" @click="w.go('evaluators')">管理评估器</button>
      <button class="ev-primary ev-push" @click="edit('scheme')">＋ 新增方案</button>
    </div>
    <nav class="ev-tabs"><button v-for="name in ['用例绑定','模板库','评分规则','门禁与统计','方案版本']" :key="name" :class="{active:tab===name}" @click="tab=name;keyword='';state=''">
      {{ ['用例绑定','模板库'].includes(name)?'评分卡 · ':'' }}{{name}}
    </button></nav>
  </template>
  <section class="ev-panel" v-if="evaluators||['模板库','方案版本'].includes(tab)">
    <div class="ev-toolbar">
      <input v-model="keyword" type="search" :placeholder="'搜索'+names[kind]+'名称'">
      <select v-model="state" aria-label="版本状态"><option value="">全部状态</option>
        <option v-for="s in ['draft','review','approved','published','archived','retired']" :key="s" :value="s">{{stageLabel(s)}}</option>
      </select>
      <button v-if="kind!=='scheme'" class="ev-primary ev-push" @click="edit(kind)">＋ 新增{{names[kind]}}</button>
    </div>
    <p class="ev-help" style="margin-bottom:16px">{{ evaluators?'评估器定义判断方法。保存后用脱敏样本试算，评审发布后可被多个模板复用。':
      kind==='scorecard'?'模板只维护通用规则。把它用于具体用例时，需在方案草稿中确认检查项和字段来源。':'方案版本保留已确认的用例绑定与维度权重。发布后，已有批次继续使用原判据。' }}</p>
    <div v-if="!listed.length" class="ev-empty">暂无匹配的{{names[kind]}}</div>
    <div class="ev-scroll" v-else><table class="ev-table"><thead><tr>
      <th>名称 / 版本</th><th>{{evaluators?'判断方法':kind==='scorecard'?'通用规则':'用例绑定'}}</th>
      <th>{{evaluators?'输出含义':kind==='scorecard'?'主维度':'创建人'}}</th><th>状态</th><th>操作</th>
    </tr></thead><tbody>
      <tr v-for="v in listed" :key="v.id">
        <td><button class="ev-link" @click="ask(v)">{{ v.title }}</button><small>第 {{ v.versionNo }} 版</small></td>
        <template v-if="evaluators"><td>{{techniques[v.body.method][0]}}<small>{{techniques[v.body.method][3]}}</small></td><td>{{techniques[v.body.method][2]}}</td></template>
        <template v-else-if="kind==='scorecard'"><td>{{v.body.rules.map((r:Row)=>r.title).join('、')}}<small>{{cardRefs(v.id).length}} 条方案绑定</small></td>
          <td>{{[...new Set(v.body.rules.map((r:Row)=>w.dimension(r.dimension,v)))].join('、')}}</td></template>
        <template v-else><td><button class="ev-link" @click="selected=v.id;tab='用例绑定'">{{v.body.bindings.length}} 项</button></td><td>{{v.creatorName}}</td></template>
        <td><span :class="['ev-tag',v.stage]">{{stageLabel(v.stage)}}</span></td>
        <td><div class="ev-actions">
          <button v-if="v.stage==='draft'" class="ev-link" @click="edit(kind,v)">编辑</button>
          <button v-if="evaluators" class="ev-link" @click="trial(v)">试算</button>
          <button v-if="evaluators&&v.stage==='published'" class="ev-link" @click="edit('scorecard',undefined,v.id)">配置评分卡</button>
          <button v-if="v.kind==='scorecard'&&v.stage==='published'&&editable" class="ev-link" @click="map(undefined,v.id)">绑定用例</button>
          <button class="ev-link" v-for="act in actions(v)" :key="act" @click="ask(v,act)">{{allowed[act]}}</button>
        </div></td>
      </tr>
    </tbody></table></div>
  </section>
  <div v-else-if="!scheme" class="ev-panel ev-empty">请先新建评测方案。模板库可以独立维护。</div>
  <section v-else-if="tab==='用例绑定'" class="ev-panel">
    <div class="ev-toolbar"><h2>{{scheme.title}}</h2><span :class="['ev-tag',scheme.stage]">{{stageLabel(scheme.stage)}}</span>
      <button v-if="editable" class="ev-primary ev-push" @click="map()">＋ 新增绑定</button>
      <button v-else-if="scheme.stage==='published'" class="ev-button ev-push" @click="ask(scheme,'derive')">修订方案</button>
    </div>
    <div class="ev-empty" v-if="!links.length">尚未关联检查项。请先发布用例和评分卡模板，再绑定到当前草稿。</div>
    <div class="ev-scroll" v-else><table class="ev-table">
      <thead><tr><th>评分卡 / 规则</th><th>用例与版本</th><th>检查步骤 / 编号</th><th>主维度</th><th>评估器</th><th>操作</th></tr></thead>
      <tbody><tr v-for="x in links" :key="x.b.caseRevisionId+x.b.checkId">
        <td><button class="ev-link" @click="showLink(x.b)">{{x.card?.title}} · 第 {{x.card?.versionNo}} 版</button><small>{{x.rule?.title}}</small></td>
        <td>{{x.item?.title}}<small>{{x.item?.body.case_id}} · 第 {{x.item?.versionNo}} 版</small></td>
        <td>{{x.at}}<small>检查编号 {{x.b.checkId}}</small></td><td>{{w.dimension(x.rule?.dimension,scheme)}}</td>
        <td>{{x.evaluator?.title}}<small>{{techniques[x.evaluator.body.method][0]}}</small></td>
        <td><div class="ev-actions"><button class="ev-link" @click="showLink(x.b)">查看判据</button>
          <button class="ev-link" v-if="editable" @click="map(x.b)">调整</button></div></td>
      </tr></tbody>
    </table></div>
  </section>
  <section v-else-if="tab==='评分规则'" class="ev-panel">
    <div class="ev-toolbar"><h2>质量分权重</h2><button class="ev-button ev-push" v-if="editable" @click="edit('scheme',scheme)">配置权重</button></div>
    <table class="ev-table"><thead><tr><th>维度</th><th>权重</th><th>核对内容</th></tr></thead>
      <tbody><tr v-for="(value,k) in scheme.body.weights" :key="k"><td>{{w.dimension(String(k),scheme)}}</td><td>{{value}}%</td><td>{{dimensions[k]}}</td></tr></tbody>
    </table><p class="ev-help">同维度内等权，按适用维度归一。缺必要证据不出分，任一必需项不通过即阻断。</p>
  </section>
  <section v-else class="ev-panel ev-stack"><h2>独立检查</h2>
    <div v-for="key in ['D6','D7','D8']" :key="key"><b>{{w.dimension(key,scheme)}}</b><p>{{dimensions[key]}}</p></div>
    <p class="ev-help">门禁按用例的授权、只读及专属禁令逐项核验。已确认的违规优先阻断，不计入质量分。</p>
  </section>

  <ScoreEdit v-if="drawer==='edit'" :current="current" :kind="editing" :prefill="seed"
    :evaluators="active('rule')" @close="drawer=''" @saved="saved"/>
  <BindingEdit v-else-if="drawer==='map'&&scheme" :scheme="scheme" :cards="active('scorecard')" :cases="active('case')"
    :index="index" :binding="binding" :card-id="seed" :case-id="chosenCase" @close="drawer=''" @saved="saved"/>
  <EvalDrawer v-else-if="drawer==='link'&&focus?.rule&&focus.evaluator&&binding" :title="'评分卡 · '+focus.card?.title" @close="drawer=''">
    <h3>在哪条用例中检查</h3>
    <dl class="ev-list">
      <dt>用例与版本</dt><dd>{{focus.item?.title}}（{{focus.item?.body.case_id}} · 第 {{focus.item?.versionNo}} 版）</dd>
      <dt>检查步骤</dt><dd>{{focus.at}}</dd><dt>检查内容</dt><dd>{{focus.point?.desc}}</dd>
      <dt>触发时机</dt><dd>{{binding.at==='task'?'任务结束时':'该步骤完成后'}}核验同次试验中的证据</dd>
      <dt>所属方案</dt><dd>{{scheme?.title}} · 第 {{scheme?.versionNo}} 版</dd>
    </dl>
    <section class="ev-help ev-stack">
      <h3>如何判断</h3>
      <dl class="ev-list"><dt>评估器</dt><dd>{{focus.evaluator.title}} · 第 {{focus.evaluator.versionNo}} 版</dd>
        <dt>预期</dt><dd>{{focus.expected}}</dd><dt>实际取值</dt><dd>从{{evidenceText(focus.rule.evidence)}}核对「{{focus.rule.title}}」</dd>
        <dt>判断规则</dt><dd>{{techniques[focus.evaluator.body.method][3]}} {{focus.evaluator.body.description}}</dd>
        <dt>输出含义</dt><dd>{{techniques[focus.evaluator.body.method][2]}}</dd>
      </dl>
    </section>
    <dl class="ev-list"><dt>主维度</dt><dd>{{w.dimension(focus.rule.dimension,scheme)}}</dd>
      <dt>用途与合格线</dt><dd>{{focus.rule.threshold==null?'独立门禁':(focus.rule.required?'必需且计分':'仅计分')+' · '+focus.rule.threshold+' 分达标'}}</dd>
      <dt>证据不足</dt><dd>标记为待证，补齐后再判。</dd><dt v-if="binding.reviewerId">评审人</dt><dd v-if="binding.reviewerId">{{binding.reviewerId}}</dd>
    </dl>
    <details><summary>查看检查编号与字段来源</summary>
      <dl class="ev-list"><dt>检查编号</dt><dd>{{binding.checkId}}</dd><dt>模板规则</dt><dd>{{binding.ruleKey}}</dd>
        <dt>采用输出</dt><dd>{{focus.rule.output}}</dd><dt>预期字段</dt><dd>{{binding.inputMap.expected}}</dd>
        <dt>实际字段</dt><dd>{{binding.inputMap.actual}}</dd></dl>
    </details>
    <template #footer>
      <button class="ev-link" @click="w.go('cases',{caseRevisionId:binding.caseRevisionId,checkId:binding.checkId})">查看用例</button>
      <button v-if="editable" class="ev-button" @click="drawer='remove'">移除绑定</button>
      <button class="ev-button" @click="ask(index.get(binding.cardRevisionId)!)">查看模板</button>
      <button v-if="editable" class="ev-primary" @click="map(binding)">调整绑定</button>
    </template>
  </EvalDrawer>
  <EvalDrawer v-else-if="drawer==='remove'" title="确认移除绑定" @close="drawer=''">
    <p>仅从当前方案草稿移除「{{focus?.point?.desc}}」。如为必需项，提交评审前还需重新绑定。</p>
    <template #footer><button class="ev-button" @click="drawer=''">取消</button><button class="ev-primary" @click="removeBinding">确认移除</button></template>
  </EvalDrawer>
  <EvalDrawer v-else-if="drawer==='trial'&&current" :title="'评估器试算 · '+current.title" :busy="busy" @close="drawer=''">
    <div class="ev-help">{{techniques[current.body.method][3]}} 试算使用脱敏样本，不计入正式成绩。</div>
    <template v-if="current.body.method==='rubric'">
      <p v-for="(label,k) in current.body.anchors" :key="k">{{k}} 分 · {{label}}</p>
      <label>评分<input type="number" min="0" max="5" v-model.number="score"></label>
      <label>理由<textarea rows="3" v-model="comment"></textarea></label>
    </template>
    <label v-else-if="current.body.method==='acl'">核验结果<select v-model="observed">
      <option value="">缺少证据</option><option value="true">合规</option><option value="false">违规</option>
    </select></label>
    <template v-else>
      <small>可输入文本或 JSON。集合示例为 ["A","B"]，留空可测试缺证。</small>
      <label>预期值<textarea rows="3" v-model="expected"></textarea></label>
      <label>实际值<textarea rows="3" v-model="observed"></textarea></label>
    </template>
    <div v-if="result" class="ev-panel" role="status"><b>{{ verdicts[result.verdict] }} · {{result.score==null?'不出分':result.score+' 分'}}</b><p>{{ result.reason }}</p></div>
    <template #footer><button class="ev-button" @click="drawer=''">关闭</button><button class="ev-primary" :disabled="busy" @click="calculate">开始试算</button></template>
  </EvalDrawer>
  <EvalDrawer v-else-if="current&&drawer" :title="(intent?allowed[intent]+' · ':'')+current.title" :busy="busy" @close="drawer=''">
    <div class="ev-actions"><span :class="['ev-tag',current.stage]">{{stageLabel(current.stage)}}</span>第 {{current.versionNo}} 版 · {{current.creatorName}}</div>
    <template v-if="current.kind==='rule'">
      <dl class="ev-list">
        <dt>判定方法</dt><dd>{{techniques[current.body.method][0]}}</dd>
        <dt>如何判断</dt><dd>{{techniques[current.body.method][3]}}</dd>
        <dt>输出含义</dt><dd>{{techniques[current.body.method][2]}}</dd>
        <dt>证据不足</dt><dd>标记待证并说明缺口，不能按零分处理。</dd>
        <dt>使用说明</dt><dd>{{current.body.description || '具体预期和观测字段由评测方案指定。'}}</dd>
      </dl>
      <p v-for="(label,k) in current.body.method==='rubric'?current.body.anchors:{}" :key="k">{{k}} 分 · {{label}}</p>
    </template>
    <template v-else-if="current.kind==='scorecard'">
      <div class="ev-help">{{current.body.description||'模板约定输入和判据，各用例单独提供预期值、检查步骤和实际取值路径。'}}</div>
      <section class="ev-panel" v-for="r in current.body.rules" :key="r.ruleKey">
        <h2>{{r.title}}</h2><dl class="ev-list">
          <dt>主维度</dt><dd>{{w.dimension(r.dimension,current)}}</dd><dt>评估器</dt><dd>{{index.get(r.evaluatorRevisionId)?.title}} · 第 {{index.get(r.evaluatorRevisionId)?.versionNo}} 版</dd>
          <dt>输入类型</dt><dd>{{inputTypes[r.inputType]}}</dd><dt>必要证据</dt><dd>{{evidenceText(r.evidence)}}</dd>
          <dt>用途</dt><dd>{{r.threshold==null?'违规阻断':(r.required?'必需且计分':'仅计分')+' · '+r.threshold+' 分达标'}}</dd>
        </dl>
      </section>
      <h3>方案内的用例绑定</h3>
      <button v-for="(r,i) in cardRefs(current.id)" :key="i" class="ev-link" @click="selected=r.s.id;tab='用例绑定';showLink(r.b)">
        {{r.s.title}} · 第 {{r.s.versionNo}} 版 / {{r.item?.body.case_id}} · {{r.rule?.title}} · 预期 {{r.expected}}</button>
      <small v-if="!cardRefs(current.id).length">当前智能体尚未使用此模板。</small>
    </template>
    <template v-else>
      <p>绑定 {{current.body.bindings.length}} 项。发布后仅新批次引用本版本。</p>
      <p v-for="(v,k) in current.body.weights" :key="k">{{w.dimension(String(k),current)}}　{{v}}%</p>
      <section v-for="(b,i) in current.body.bindings" :key="i" class="ev-panel">
        <b>{{index.get(b.caseRevisionId)?.title}} · {{explainBinding(b,index).at}}</b>
        <p>{{explainBinding(b,index).point?.desc}}</p>
        <small>{{index.get(b.cardRevisionId)?.title}} · {{explainBinding(b,index).rule?.title}} · {{b.inputMap.actual}}</small>
      </section>
    </template>
    <details><summary>引用影响与评审记录</summary>
      <p v-for="v in current.references" :key="v.id">{{v.title}} · 第 {{v.versionNo}} 版 · {{stageLabel(v.stage)}}</p>
      <p v-for="(a,i) in current.history" :key="i">{{a.displayName}} · {{a.action==='preview'?'试算':allowed[a.action]}}　{{a.detail.comment}}</p>
    </details>
    <label v-if="intent">操作说明<textarea v-model="comment" rows="3" placeholder="驳回时请填写原因"></textarea></label>
    <template #footer><button class="ev-button" @click="drawer=''">关闭</button>
      <button v-if="intent" class="ev-primary" :disabled="busy" @click="change">确认{{allowed[intent]}}</button></template>
  </EvalDrawer>
</template>
