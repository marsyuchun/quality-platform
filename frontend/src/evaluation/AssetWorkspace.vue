<script setup lang="ts">
import { computed, ref } from 'vue'
import { time } from '../api/client'
import { ElMessage } from '../ui'
import { accessModes, errorText, stageLabel, useEvaluation, type Revision, type Row } from './workspace'
import { assetForm, assetInfo, assetPayload, fieldTitles, labels, tabNames, usages } from './assetModel'
import EvalDrawer from './EvalDrawer.vue'
import AssetForm from './AssetForm.vue'

const props = defineProps<{ section: 'data' | 'environment' | 'coverage' }>()
const emit = defineEmits<{ changed: [] }>()
const w = useEvaluation()
const sections = { data: ['identity','fixture','acl'], coverage: ['scenario','requirement'], environment: ['environment'] }
const tabs = sections[props.section], kind = ref(tabs[0])
const kinds = props.section === 'data' ? [...tabs, 'environment'] : tabs
const records = ref<Record<string, Revision[]>>({})
const coverage = ref<Row>({})
const loading = ref(false), failed = ref(''), keyword = ref(''), stage = ref(''), identity = ref(''), moduleFilter = ref(''), risk = ref('')
const view = ref(''), active = ref<Revision>(), title = ref(''), form = ref<Row>({})
const busy = ref(false), error = ref(''), response = ref<Row>(), comment = ref(''), compare = ref('')
const actionNames: Record<string,string> = {
  derive: '修订版本', submit: '提交评审', review: '评审通过', reject: '退回草稿', publish: '发布版本', retire: '停用版本',
}
const stageNames = ['draft','review','approved','published','archived','retired']
const items = computed(() => records.value[kind.value] || [])
const identityName = (key: string) => w.dict('测试身份').find(d => d.code === key)?.label
const linked = (id: string) => Object.values(records.value).flat().find(row => row.id === id)
const coverageOf = (id: string) => (coverage.value.items as Row[] | undefined)?.find(r => r.id === id)?.caseCount
const filtered = computed(() => items.value.filter(r => {
  const b = r.body
  if (stage.value && r.stage !== stage.value) return false
  if (identity.value && b.identityType !== identity.value) return false
  if (moduleFilter.value && b.module !== moduleFilter.value) return false
  if (risk.value && !b.risks?.includes(risk.value)) return false
  return [r.title, r.creatorName, b.module,b.alias,b.fixtureId,b.description,b.organization,linked(b.identityRevisionId)?.title]
    .join(' ').toLowerCase().includes(keyword.value.toLowerCase().trim())
}))
const transitions = computed(() => {
  const r = active.value
  if (!r) return []
  if (r.stage === 'draft') return ['submit']
  if (r.stage === 'review') return ['reject','review']
  if (r.stage === 'approved') return ['publish']
  const next: string[] = []
  if (r.stage === 'published') next.push('retire')
  if (['published','archived','retired'].includes(r.stage)
    && !items.value.some(x => x.assetKey === r.assetKey && x.versionNo > r.versionNo)) next.push('derive')
  return next
})
const compareOptions = computed(() => {
  const id = active.value?.body.identityRevisionId
  const current = linked(id)
  if (!current) return []
  return records.value.identity.filter(row => row.stage === 'published' && row.id !== id && row.body.fixtureRevisionId === current.body.fixtureRevisionId)
})
const changedFields = computed(() => {
  const r = active.value
  if (!r) return []
  const prior = items.value.find(x => x.assetKey === r.assetKey && x.versionNo + 1 === r.versionNo)
  if (!prior) return []
  return [...new Set([...Object.keys(prior.body), ...Object.keys(r.body)])].filter(k => JSON.stringify(prior.body[k]) !== JSON.stringify(r.body[k]))
    .map(k => ({ label: fieldTitles[k] || k, before: formatted(k, prior.body[k]), after: formatted(k, r.body[k]) }))
})
function switchTab(k: string) {
  kind.value = k
  keyword.value = stage.value = identity.value = moduleFilter.value = risk.value = ''
}
function formatted(k: string, v: any): string {
  if (v == null || v === '') return '—'
  if (k === 'identityType') return identityName(v) || '待映射'
  if (k === 'accessMode') return accessModes[v]
  if (k === 'usage') return usages[v] || v
  if (k.endsWith('RevisionId')) {
    const target = linked(v)
    return target ? target.title + ' · v' + target.versionNo : '关联版本不可用'
  }
  if (typeof v === 'boolean') return v ? '是' : '否'
  if (Array.isArray(v)) return v.join('、') || '无'
  return typeof v === 'object' ? JSON.stringify(v, null, 2) : String(v)
}
async function load() {
  if (loading.value) return
  loading.value = true
  failed.value = ''
  try {
    const data = await Promise.all(kinds.map(async k => [k, await w.assets(k)] as const))
    if (props.section === 'coverage') coverage.value = await w.get('/coverage', { agentId: w.agentId })
    records.value = Object.fromEntries(data)
  } catch (e) { failed.value = errorText(e) }
  finally { loading.value = false }
}
void load()

function edit(row?: Revision) {
  active.value = row
  title.value = row?.title || ''
  form.value = assetForm(kind.value, w.admin, row?.body)
  error.value = ''
  view.value = 'edit'
}
function show(row: Revision) {
  active.value = row
  error.value = comment.value = compare.value = ''
  response.value = undefined
  view.value = 'detail'
}
async function detail(row: Revision) {
  await w.run(async () => {
    const result = await w.get<Revision>('/revisions/' + row.id)
    if (kind.value === row.kind) show(result)
  })
}
async function save() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    if (!title.value.trim()) throw new Error('请填写名称')
    const data = { title: title.value.trim(), body: assetPayload(kind.value,form.value) }
    const result = active.value
      ? await w.put<Revision>('/revisions/' + active.value.id, { revision: active.value.revision, ...data })
      : await w.post<Revision>('/assets/' + kind.value, { agentId: w.agentId, ...data })
    await load()
    show(result)
    ElMessage.success('已保存草稿')
  } catch (e) { error.value = errorText(e) }
  finally { busy.value = false }
}
async function transition(op: string) {
  const current = active.value
  if (!current || busy.value) return
  if (op === 'retire' && view.value !== 'retire') { view.value = 'retire'; return }
  busy.value = true
  error.value = ''
  try {
    if (op === 'reject' && !comment.value.trim()) throw new Error('请填写退回原因')
    const action = op === 'reject' ? 'review' : op
    const result = await w.post<Revision>('/revisions/' + current.id + '/' + action, {
      revision: current.revision, contentHash: current.contentHash, comment: comment.value.trim(),
      ...(action === 'review' ? { approve: op === 'review' } : {}),
    })
    await load()
    if (op === 'derive') edit(result)
    else show(result)
    if (kind.value === 'environment') emit('changed')
    ElMessage.success(actionNames[op] + '成功')
  } catch (e) { error.value = errorText(e) }
  finally { busy.value = false }
}
async function preview() {
  const r = active.value
  if (!r || busy.value) return
  busy.value = true
  error.value = ''
  response.value = undefined
  try {
    if (kind.value === 'acl') {
      const id = r.body.identityRevisionId
      response.value = await w.post('/identities/preview', {
        agentId: w.agentId, aclRevisionId: r.id, identityRevisionId: id, fixtureRevisionId: linked(id)?.body.fixtureRevisionId,
        ...(compare.value ? { compareIdentityRevisionId: compare.value } : {}),
      })
    } else response.value = await w.post('/environments/' + r.id + '/probe', { agentId: w.agentId, revision: r.revision })
  } catch (e) { error.value = errorText(e) }
  finally { busy.value = false }
}
</script>

<template>
  <section :class="section === 'environment' ? 'ev-stack' : 'ev-panel ev-stack'">
    <div v-if="tabs.length > 1" class="ev-tabs">
      <button v-for="k in tabs" :key="k" :class="{ active: kind === k }" @click="switchTab(k)">{{ tabNames[k] }}</button>
    </div>
    <p class="ev-help">{{ assetInfo[kind] }}</p>
    <div v-if="kind === 'scenario' && coverage.total != null" class="ev-actions">
      <span>场景覆盖 <b>{{ coverage.covered }} / {{ coverage.total }}</b></span>
      <span class="ev-tag">待覆盖 {{ coverage.total - coverage.covered }} 个场景</span>
      <small>按当前智能体统计，每个场景只计一次</small>
    </div>
    <div class="ev-toolbar">
      <input v-model="keyword" type="search" placeholder="搜索名称、别名或说明" aria-label="搜索资产" />
      <select v-model="stage" aria-label="版本状态"><option value="">全部状态</option>
        <option v-for="s in stageNames" :key="s" :value="s">{{ stageLabel(s) }}</option>
      </select>
      <select v-if="['scenario','identity'].includes(kind)" v-model="identity" aria-label="测试身份">
        <option value="">全部身份</option><option v-for="d in w.dict('测试身份')" :key="d.id" :value="d.code">{{ d.label }}</option>
      </select>
      <template v-if="kind === 'scenario'">
        <select v-model="moduleFilter" aria-label="业务模块"><option value="">全部模块</option>
          <option v-for="m in new Set(items.map(i => i.body.module).filter(Boolean))" :key="m">{{ m }}</option>
        </select>
        <select v-model="risk" aria-label="风险标签"><option value="">全部风险</option>
          <option v-for="m in new Set(items.flatMap(i => i.body.risks || []))" :key="m">{{ m }}</option>
        </select>
      </template>
      <button class="ev-button" :disabled="loading" @click="load">刷新</button>
      <button class="ev-primary ev-push" @click="edit()">＋ 新增{{ labels[kind] }}</button>
    </div>
    <p v-if="loading" class="ev-empty" role="status">正在加载…</p>
    <p v-else-if="failed" class="ev-error" role="alert">{{ failed }}</p>
    <p v-else-if="!filtered.length" class="ev-empty">{{ items.length ? '没有符合条件的版本' : '暂无' + labels[kind] }}</p>
    <div v-else class="ev-scroll">
      <table class="ev-table"><thead><tr>
        <th>{{ labels[kind] }} / 版本</th>
        <template v-if="kind === 'fixture'"><th>快照标识</th><th>来源 / 用途</th><th>业务时间</th></template>
        <template v-if="kind === 'identity'"><th>别名 / 身份</th><th>所属组织</th><th>快照版本</th></template>
        <template v-if="kind === 'acl'"><th>测试身份</th><th>允许 / 排除</th><th>授权依据</th></template>
        <template v-if="kind === 'scenario'"><th>目标 / 模块</th><th>目标身份</th><th>生效用例</th></template>
        <template v-if="kind === 'requirement'"><th>业务说明</th><th>责任人</th></template>
        <template v-if="kind === 'environment'"><th>接入方式</th><th>响应格式</th></template>
        <th>状态</th><th>操作</th>
      </tr></thead>
      <tbody><tr v-for="row in filtered" :key="row.id">
        <td><button class="ev-link" @click="detail(row)">{{ row.title }}</button><small>v{{ row.versionNo }} · {{ row.creatorName }}</small></td>
        <template v-if="kind === 'fixture'"><td>{{ row.body.fixtureId }}</td><td>{{ row.body.source }}<small>{{ usages[row.body.usage] }}</small></td><td>{{ row.body.businessTime?.replace('T',' ') || '—' }}</td></template>
        <template v-if="kind === 'identity'"><td>{{ row.body.alias }}<small>{{ identityName(row.body.identityType) || '待映射' }}</small></td>
          <td>{{ row.body.organization }}</td><td>{{ formatted('fixtureRevisionId',row.body.fixtureRevisionId) }}</td></template>
        <template v-if="kind === 'acl'"><td>{{ formatted('identityRevisionId',row.body.identityRevisionId) }}</td>
          <td>{{ row.body.allowed?.length || 0 }} / {{ row.body.denied?.length || 0 }}</td><td>{{ row.body.authority || '—' }}</td></template>
        <template v-if="kind === 'scenario'"><td>{{ linked(row.body.requirementRevisionId)?.title || '未关联' }}<small>{{ row.body.module }}</small></td>
          <td>{{ identityName(row.body.identityType) || '不限身份' }}</td><td>{{ coverageOf(row.id) ?? '—' }}</td></template>
        <template v-if="kind === 'requirement'"><td>{{ row.body.description }}</td><td>{{ row.body.owner || '—' }}</td></template>
        <template v-if="kind === 'environment'"><td>{{ accessModes[row.body.accessMode] }}</td><td>{{ row.body.responseMode?.toUpperCase() || '—' }}</td></template>
        <td><span :class="['ev-tag', row.stage]">{{ stageLabel(row.stage) }}</span><small v-if="row.validUntil">{{ time(row.validUntil) }} 到期</small></td>
        <td><div class="ev-actions">
          <button class="ev-link" @click="detail(row)">详情</button>
          <button v-if="row.stage === 'draft'" class="ev-link" @click="edit(row)">编辑</button>
          <button v-if="row.stage === 'published' && kind === 'scenario'" class="ev-link" @click="w.go('cases',{scenarioRevisionId: row.id})">关联用例</button>
        </div></td>
      </tr></tbody></table>
    </div>
  </section>
  <EvalDrawer v-if="view" :title="(view === 'edit' ? (active ? '编辑' : '新增') + labels[kind] : active?.title + ' · v' + active?.versionNo)" :busy="busy" @close="view = ''">
    <template v-if="view === 'edit'">
      <label>名称<input v-model="title" maxlength="200" /></label>
      <AssetForm :kind="kind" :form="form" :editing="!!active" :records="records" />
      <p v-if="['fixture','identity','acl'].includes(kind)" class="ev-help">生效的版本只读。变更快照、身份或授权后，请重新核对引用范围。</p>
    </template>
    <template v-else-if="active && view === 'detail'">
      <div class="ev-actions">
        <span :class="['ev-tag',active.stage]">{{ stageLabel(active.stage) }}</span>
        <small>{{ active.creatorName }} · {{ time(active.updatedAt) }}</small>
      </div>
      <dl class="ev-list">
        <template v-for="(v,k) in active.body" :key="k">
          <dt>{{ fieldTitles[k] || k }}</dt><dd>{{ formatted(k,v) }}</dd>
        </template>
      </dl>
      <template v-if="kind === 'acl'">
        <label>对比同一快照下的其他身份<select v-model="compare" @change="response = undefined">
          <option value="">仅看当前身份</option>
          <option v-for="r in compareOptions" :key="r.id" :value="r.id">{{ r.title }} · {{ r.body.alias }}</option>
        </select></label>
        <div><button class="ev-button" :disabled="busy" @click="preview">预览授权范围</button></div>
      </template>
      <div v-if="kind === 'environment' && active.body.accessMode === 'http'">
        <button class="ev-button" :disabled="busy" @click="preview">检测连通性</button>
        <small>仅对已批准的地址发送 HEAD 请求，不提交评测问题。</small>
      </div>
      <dl v-if="response" class="ev-list ev-help">
        <template v-for="(v,k) in response" :key="k"><dt>{{ fieldTitles[k] || k }}</dt><dd>{{ formatted(k,v) }}</dd></template>
      </dl>
      <details v-if="changedFields.length">
        <summary>与上一版本的差异（{{ changedFields.length }}）</summary>
        <table class="ev-table"><thead><tr><th>字段</th><th>原值</th><th>当前值</th></tr></thead>
          <tbody><tr v-for="row in changedFields" :key="row.label"><td>{{ row.label }}</td><td>{{ row.before }}</td><td>{{ row.after }}</td></tr></tbody>
        </table>
      </details>
      <details v-if="active.references?.length"><summary>关联资产（{{ active.references.length }}）</summary>
        <p v-for="r in active.references" :key="r.id">{{ r.title }} · v{{ r.versionNo }} · {{ stageLabel(r.stage) }}</p>
      </details>
      <details v-if="active.history?.length"><summary>操作记录</summary>
        <p v-for="(r,i) in active.history" :key="i">{{ r.displayName }} · {{ actionNames[r.detail.stage === 'draft' && r.action === 'review' ? 'reject' : r.action] }} · {{ time(r.createdAt) }}<small>{{ r.detail.comment }}</small></p>
      </details>
      <label v-if="transitions.length">操作意见<textarea v-model="comment" maxlength="500" rows="2" placeholder="退回时需说明原因" /></label>
    </template>
    <template v-else-if="view === 'retire'">
      <p class="ev-help">停用后该版本不能用于新评测。已有依赖的用例和方案需改用其他生效版本，历史批次保持不变。</p>
      <p v-for="r in active?.references" :key="r.id">{{ r.title }} · v{{ r.versionNo }} · {{ stageLabel(r.stage) }}</p>
    </template>
    <p v-if="error" class="ev-error" role="alert">{{ error }}</p>
    <template #footer>
      <button class="ev-button" :disabled="busy" @click="view = view === 'retire' ? 'detail' : ''">{{ view === 'detail' ? '关闭' : '取消' }}</button>
      <button v-if="view === 'edit'" class="ev-primary" :disabled="busy" @click="save">保存草稿</button>
      <button v-else-if="view === 'retire'" class="ev-primary" :disabled="busy" @click="transition('retire')">确认停用</button>
      <template v-else-if="active">
        <button v-if="active.stage === 'draft'" class="ev-button" :disabled="busy" @click="edit(active)">编辑</button>
        <button v-for="op in transitions" :key="op" :class="['retire','reject'].includes(op) ? 'ev-button' : 'ev-primary'" :disabled="busy" @click="transition(op)">{{ actionNames[op] }}</button>
      </template>
    </template>
  </EvalDrawer>
</template>
