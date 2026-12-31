<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { time } from '../api/client'
import { errorText, stageLabel, useEvaluation, type Revision } from './workspace'
import { actions, checks, downloadRows, latest, modules } from './caseModel'
import CaseEditor from './CaseEditor.vue'
import CaseImport from './CaseImport.vue'
import CaseChecks from './CaseChecks.vue'
import EvalDrawer from './EvalDrawer.vue'

const w = useEvaluation(), route = useRoute()
const tab = ref<'case' | 'suite'>('case')
const assets = ref<Record<string, Revision[]>>({ case: [], suite: [], scenario: [] })
const loading = ref(false), failed = ref(''), saving = ref(false), error = ref('')
const q = ref(''), module = ref(''), status = ref(''), scenario = ref(''), page = ref(1)
const dialog = ref<'import' | 'edit' | 'detail' | 'suite' | ''>('')
const selection = ref<string[]>([]), current = ref<Revision>(), copy = ref(false), detailTab = ref(0)
const suiteName = ref(''), suitePicks = ref<string[]>([]), suiteFilter = ref(''), comment = ref('')
const exportFormat = ref('platform')
const isCase = computed(() => tab.value === 'case')
const versions = computed(() => assets.value[tab.value])
const latestByKey = computed(() => latest(versions.value))
const published = computed(() => assets.value.case.filter(c => c.stage === 'published'))
const suiteVersions = computed(() => {
  const shown = assets.value.case.filter(c => c.stage === 'published' || suitePicks.value.includes(c.id))
  return shown.filter(c => (c.title + ' ' + c.body.case_id).toLowerCase().includes(suiteFilter.value.toLowerCase().trim()))
})
const history = computed(() => versions.value.filter(v => v.assetKey === current.value?.assetKey).sort((a,b) => b.versionNo-a.versionNo))
const stages = ['draft','review','approved','published','archived','retired']
const verbs: Record<string,string> = { submit: '提交评审', review: '评审', publish: '发布', retire: '停用', derive: '修订版本' }
const rows = computed(() => {
  const keyword = q.value.trim().toLowerCase()
  return (status.value ? versions.value : latestByKey.value).filter(r =>
    (!status.value || r.stage === status.value) &&
    (!isCase.value || !module.value || r.body.tags?.module === module.value) &&
    (!isCase.value || !scenario.value || r.body.scenarioRevisionId === scenario.value) &&
    [r.title, r.body.case_id, r.body.tags?.scenario, r.creatorName].some(v => typeof v === 'string' && v.toLowerCase().includes(keyword)))
})
const shown = computed(() => rows.value.slice((page.value-1)*12, page.value*12))
const selector = computed({
  get: () => shown.value.length > 0 && shown.value.every(r => selection.value.includes(r.id)),
  set: all => {
    const ids = shown.value.map(r => r.id)
    selection.value = all ? [...new Set([...selection.value, ...ids])] : selection.value.filter(s => !ids.includes(s))
  },
})
watch([status,q,scenario,module], () => { page.value = 1; selection.value = [] })
function reset() {
  q.value = module.value = status.value = scenario.value = ''
  selection.value = []
  page.value = 1
}
function changeTab(value: 'case' | 'suite') {
  tab.value = value
  reset()
}
async function fetchAssets(kinds: string[]) {
  const entries = await Promise.all(kinds.map(async k => [k, await w.assets(k)] as const))
  assets.value = { ...assets.value, ...Object.fromEntries(entries) }
}
async function reload() {
  loading.value = true
  failed.value = ''
  try { await fetchAssets(['case', 'suite', 'scenario']) }
  catch (e) { failed.value = errorText(e) }
  finally { loading.value = false }
}
function close() {
  dialog.value = ''
  error.value = comment.value = ''
  current.value = undefined
}
async function saved() {
  close()
  reset()
  await reload()
}
function editSuite(row?: Revision) {
  current.value = row
  suiteName.value = row?.title || ''
  suitePicks.value = row ? [...row.body.caseRevisionIds] : selection.value.filter(id => published.value.some(v => v.id === id))
  suiteFilter.value = ''
  dialog.value = 'suite'
}
async function editCase(row?: Revision, asCopy = false) {
  await w.run(async () => {
    await fetchAssets(['fixture', 'identity', 'acl', 'requirement'])
    copy.value = asCopy
    current.value = row
    dialog.value = 'edit'
  })
}
async function detail(row: Revision, index = 0) {
  await w.run(async () => {
    const [v] = await Promise.all([
      w.get<Revision>('/revisions/' + row.id),
      row.kind === 'case' ? fetchAssets(['scheme','scorecard']) : Promise.resolve(),
    ])
    if (v.agentId !== w.agentId || v.kind !== row.kind) throw Error('请在当前智能体下查看用例')
    error.value = comment.value = ''
    current.value = v
    detailTab.value = index
    dialog.value = 'detail'
  })
}
function create() {
  if (isCase.value) void editCase()
  else editSuite()
}
function edit(row: Revision) {
  if (row.kind === 'case') void editCase(row)
  else editSuite(row)
}
async function saveSuite() {
  if (saving.value) return
  saving.value = true
  error.value = ''
  try {
    if (!suiteName.value.trim() || !suitePicks.value.length) throw Error('请填写评测集名称，至少选择一条生效用例')
    if (suitePicks.value.some(id => !published.value.some(v => v.id === id))) throw Error('移除已失效的版本后再保存')
    const body = { ...current.value?.body, caseRevisionIds: suitePicks.value }
    const title = suiteName.value.trim()
    if (current.value) await w.put('/revisions/'+current.value.id, { revision: current.value.revision, title, body })
    else await w.post('/assets/suite', { agentId: w.agentId, title, body })
    tab.value = 'suite'
    await saved()
  } catch (e) { error.value = errorText(e) }
  finally { saving.value = false }
}
async function transition(action: string, approve = true) {
  const v = current.value
  if (!v || saving.value) return
  saving.value = true
  error.value = ''
  try {
    if ((!approve || action === 'retire') && !comment.value.trim()) throw Error('请填写处理原因')
    const result = await w.post<Revision>('/revisions/' + v.id + '/' + action, {
      revision: v.revision, comment: comment.value.trim(), contentHash: v.contentHash,
      ...(action === 'review' ? { approve } : {}),
    })
    await saved()
    if (action === 'derive') edit(result)
  } catch (e) { error.value = errorText(e) }
  finally { saving.value = false }
}
async function download() {
  if (saving.value || !selection.value.length) return
  saving.value = true
  try {
    await w.run(async () => {
      if (selection.value.length > 200) throw Error('单次最多导出 200 条用例，请分批导出')
      const result = await w.post('/cases/export', { agentId: w.agentId, revisionIds: selection.value, format: exportFormat.value })
      downloadRows(result.rows, w.agent.agentKey + '-cases-' + exportFormat.value)
    })
  } finally { saving.value = false }
}
onMounted(async () => {
  await reload()
  if (failed.value) return
  const id = route.query.scenarioRevisionId
  if (typeof id === 'string' && assets.value.scenario.some(s => s.id === id)) {
    scenario.value = id
    if (!rows.value.length) await editCase()
  }
  const target = assets.value.case.find(c => c.id === (route.query.caseRevisionId || route.query.revisionId))
  if (target) await detail(target, route.query.checkId ? 1 : 0)
})
</script>

<template>
  <section class="ev-panel">
    <div class="ev-toolbar">
      <div class="ev-tabs">
        <button :class="{ active: isCase }" @click="changeTab('case')">用例管理 · {{ latest(assets.case).length }}</button>
        <button :class="{ active: !isCase }" @click="changeTab('suite')">评测集 · {{ latest(assets.suite).length }}</button>
      </div>
      <div class="ev-actions ev-push">
        <button v-if="isCase" class="ev-button" @click="dialog = 'import'">导入用例</button>
        <button class="ev-primary" @click="create">{{ isCase ? '＋ 新增用例' : '＋ 新建评测集' }}</button>
      </div>
    </div>
    <p v-if="failed" class="ev-error" role="alert">{{ failed }} <button class="ev-link" @click="reload">重试</button></p>
    <p v-else-if="loading" class="ev-empty" role="status">加载版本信息…</p>
    <template v-else>
      <div v-if="versions.length" class="ev-toolbar">
        <input v-model="q" type="search" :placeholder="isCase ? '用例名称、编号、场景或创建人' : '评测集名称或创建人'" aria-label="搜索名称或创建人" />
        <select v-if="isCase" v-model="module" aria-label="按模块筛选">
          <option value="">全部模块</option><option v-for="(label, key) in modules" :key="key" :value="key">{{ label }}</option>
        </select>
        <select v-if="isCase" v-model="scenario" aria-label="按场景筛选">
          <option value="">全部场景</option><option v-for="r in assets.scenario" :key="r.id" :value="r.id">{{ r.title }} · 第 {{ r.versionNo }} 版</option>
        </select>
        <select v-model="status" aria-label="按版本状态筛选">
          <option value="">最新版本</option><option v-for="s in stages" :key="s" :value="s">{{ stageLabel(s) }}</option>
        </select>
        <button class="ev-button" @click="reset">重置</button>
      </div>
      <div v-if="isCase && selection.length" class="ev-toolbar">
        <span class="ev-tag">已选 {{ selection.length }} 条</span>
        <button class="ev-link" @click="selection=[]">清空选择</button>
        <button class="ev-button" :disabled="selection.some(id => !published.some(v => v.id === id))" @click="editSuite()">加入新评测集</button>
        <select v-model="exportFormat" aria-label="导出格式"><option value="platform">当前版本（含平台信息）</option><option value="original">导入原稿（未导入则为当前版本）</option></select>
        <button class="ev-button" :disabled="saving" @click="download">导出 JSONL</button>
      </div>
      <div v-if="!rows.length" class="ev-empty">
        <h2>{{ versions.length ? '没有匹配的记录' : isCase ? '当前智能体还没有用例' : '当前智能体还没有评测集' }}</h2>
        <p v-if="!versions.length">{{ isCase ? '先准备业务场景、数据快照与测试身份。用例可以提前保存为草稿。' : '将已生效的用例版本组合成评测集，供评测计划使用。' }}</p>
        <button v-if="versions.length" class="ev-link" @click="reset">清除筛选</button>
        <div v-else-if="isCase" class="ev-actions center">
          <button class="ev-link" @click="w.go('coverage')">查看场景覆盖</button>
          <button class="ev-link" @click="w.go('data')">维护数据与身份</button>
        </div>
        <button v-else class="ev-link" @click="changeTab('case'); status='published'">查看生效用例</button>
      </div>
      <template v-else>
        <div class="ev-scroll">
          <table class="ev-table">
            <thead><tr>
              <th v-if="isCase"><input v-model="selector" type="checkbox" aria-label="选择本页用例" /></th>
              <th>{{ isCase ? '用例名称 / 编号' : '评测集名称' }}</th>
              <template v-if="isCase"><th>主模块 / 场景</th><th>测试身份</th><th>步骤 / 检查</th></template>
              <th v-else>用例数量</th>
              <th>版本与状态</th><th>创建人</th><th>操作</th>
            </tr></thead>
            <tbody><tr v-for="r in shown" :key="r.id">
              <td v-if="isCase"><input v-model="selection" type="checkbox" :value="r.id" :aria-label="'选择 '+r.title" /></td>
              <td><button class="ev-link" @click="detail(r)">{{ r.title }}</button><small v-if="isCase">{{ r.body.case_id }}</small></td>
              <template v-if="isCase">
                <td>{{ modules[r.body.tags?.module] || '待归类' }}<small>{{ r.body.tags?.scenario || '待关联' }}</small></td>
                <td>{{ r.body.tags?.actor || '待关联' }}</td>
                <td>{{ r.body.spec?.steps?.length || 1 }} 步 · {{ checks(r.body).length }} 项</td>
              </template>
              <td v-else>{{ r.body.caseRevisionIds?.length || 0 }}</td>
              <td>第 {{ r.versionNo }} 版　<span :class="['ev-tag',r.stage]">{{ stageLabel(r.stage) }}</span></td>
              <td>{{ r.creatorName }}</td>
              <td><div class="ev-actions">
                <button class="ev-link" @click="detail(r)">详情</button>
                <button v-if="r.stage === 'draft'" class="ev-link" @click="edit(r)">编辑</button>
                <button v-if="isCase" class="ev-link" @click="detail(r,1)">检查项</button>
              </div></td>
            </tr></tbody>
          </table>
        </div>
        <el-pagination v-if="rows.length > 12" v-model:current-page="page" :total="rows.length" :page-size="12" layout="prev, pager, next" :pager-count="5" />
      </template>
    </template>
  </section>

  <CaseEditor v-if="dialog === 'edit'" :source="current" :copy="copy" :scenario-id="scenario" :assets="assets" @close="close" @saved="saved" />
  <CaseImport v-else-if="dialog === 'import'" @close="close" @saved="saved" />

  <EvalDrawer v-else-if="dialog === 'suite'" :title="current ? '编辑评测集' : '新建评测集'" :busy="saving" @close="close">
    <label>评测集名称<input v-model.trim="suiteName" maxlength="200" /></label>
    <p class="ev-help">仅可选择已生效的用例，保存后锁定所选版本。修订用例不会自动替换已选版本。</p>
    <div class="ev-actions">
      <input v-model="suiteFilter" type="search" placeholder="用例编号或名称" aria-label="筛选用例" />
      <span>已选 {{ suitePicks.length }} 条</span>
    </div>
    <p v-if="!suiteVersions.length" class="ev-empty">没有匹配的生效用例</p>
    <label v-for="v in suiteVersions" :key="v.id" class="ev-actions">
      <input v-model="suitePicks" type="checkbox" :value="v.id" :disabled="v.stage !== 'published' && !suitePicks.includes(v.id)" />
      {{ v.body.case_id }} · {{ v.title }} · 第 {{ v.versionNo }} 版
      <span :class="['ev-tag',v.stage]">{{ stageLabel(v.stage) }}</span>
    </label>
    <p v-if="error" class="ev-error" role="alert">{{ error }}</p>
    <template #footer>
      <button class="ev-button" :disabled="saving" @click="close">取消</button>
      <button class="ev-primary" :disabled="saving" @click="saveSuite">保存草稿</button>
    </template>
  </EvalDrawer>

  <EvalDrawer v-else-if="dialog === 'detail' && current" :key="current.id" :title="current.title" :busy="saving" @close="close">
    <div class="ev-actions">
      <span v-if="isCase" class="ev-tag">{{ current.body.case_id }}</span>
      <strong>第 {{ current.versionNo }} 版</strong>
      <span :class="['ev-tag',current.stage]">{{ stageLabel(current.stage) }}</span>
      <small>{{ current.creatorName }} · {{ time(current.createdAt) }}</small>
    </div>
    <div class="ev-tabs">
      <button v-for="(label, i) in (isCase ? ['步骤与身份','检查与门禁','评审与版本','完整定义'] : ['用例清单','评审与版本'])"
        :key="label" :class="{active: detailTab===i}" @click="detailTab=i">{{ label }}</button>
    </div>
    <template v-if="isCase && detailTab === 0">
      <dl class="ev-list">
        <dt>场景</dt><dd>{{ current.body.tags?.scenario || '待关联' }}</dd>
        <dt>验收目标</dt><dd>{{ current.body.goal || '待维护' }}</dd>
        <dt>业务域</dt><dd>{{ current.body.tags?.business_domain || '待维护' }}</dd>
        <dt>测试账号别名</dt><dd>{{ current.body.tags?.actor || '待关联' }}</dd>
        <dt>数据快照</dt><dd>{{ current.body.tags?.fixture_id || '待关联' }}</dd>
        <dt>评分口径</dt><dd>{{ current.body.tags?.rubric_version || '待确认' }}</dd>
      </dl>
      <h3>用户输入与操作</h3>
      <section v-if="current.body.spec?.task" class="ev-help prompt">{{ current.body.spec.task }}</section>
      <section v-for="(s,i) in current.body.spec?.steps" :key="s.id" class="ev-panel">
        <h3>第 {{ Number(i)+1 }} 步 · {{ actions[s.action] || '操作' }}</h3>
        <p class="prompt">{{ s.text }}</p>
      </section>
    </template>
    <CaseChecks v-else-if="isCase && detailTab === 1" :version="current" :assets="assets" />
    <template v-else-if="!isCase && !detailTab">
      <h3>已选 {{ current.body.caseRevisionIds.length }} 个用例版本</h3>
      <div v-for="r in assets.case.filter(v => current?.body.caseRevisionIds.includes(v.id))" :key="r.id" class="ev-actions">
        <button class="ev-link" @click="changeTab('case'); detail(r)">{{ r.body.case_id }} · {{ r.title }}</button>
        第 {{ r.versionNo }} 版<span :class="['ev-tag', r.stage]">{{ stageLabel(r.stage) }}</span>
      </div>
    </template>
    <template v-else-if="detailTab === 3">
      <p class="ev-help">技术追溯保留原始标识及字段类型。主维度的中文解释在「检查与门禁」查看。</p>
      <pre>{{ JSON.stringify(current.body, null, 2) }}</pre>
    </template>
    <template v-else>
      <h3>版本历史</h3>
      <div v-for="v in history" :key="v.id" class="ev-actions">
        <button class="ev-link" @click="detail(v)">第 {{ v.versionNo }} 版 · {{ v.title }}</button>
        <span :class="['ev-tag',v.stage]">{{ stageLabel(v.stage) }}</span>
        <small>{{ v.creatorName }} · {{ time(v.createdAt) }}</small>
      </div>
      <h3>当前版本评审记录</h3>
      <small v-if="!current.history?.length">尚无评审记录</small>
      <div v-for="(event,i) in current.history" :key="i">
        <b>{{ event.action==='review' ? event.detail.stage==='draft' ? '驳回' : '评审通过' : verbs[event.action] }}</b>
        {{ event.displayName }} · {{ time(event.createdAt) }}
        <p>{{ event.detail.comment }}</p>
      </div>
      <h3>引用本版本</h3>
      <small v-if="!current.references?.length">暂无其他资产引用</small>
      <p v-for="r in current.references" :key="r.id">{{ r.title }} · 第 {{ r.versionNo }} 版 · {{ stageLabel(r.stage) }}</p>
    </template>
    <label v-if="['review','approved','published'].includes(current.stage)">
      处理意见<textarea v-model="comment" maxlength="500" rows="2" placeholder="说明证据、评审结论，或停用原因和替代版本"></textarea>
    </label>
    <template #footer>
      <p v-if="error" class="ev-error" role="alert">{{ error }}</p>
      <button v-if="isCase" class="ev-button" :disabled="saving" @click="editCase(current,true)">另存为新用例</button>
      <template v-if="current.stage === 'draft'">
        <button class="ev-button" :disabled="saving" @click="edit(current)">编辑草稿</button>
        <button class="ev-primary" :disabled="saving" @click="transition('submit')">提交评审</button>
      </template>
      <template v-if="current.stage === 'review'">
        <button class="ev-button" :disabled="saving" @click="transition('review', false)">驳回</button>
        <button class="ev-primary" :disabled="saving" @click="transition('review')">评审通过</button>
      </template>
      <button v-if="current.stage === 'approved'" class="ev-primary" :disabled="saving" @click="transition('publish')">发布此版本</button>
      <button v-if="current.stage === 'published'" class="ev-button" :disabled="saving" @click="transition('retire')">停用</button>
      <button v-if="history[0]?.id === current.id && ['published','retired','archived'].includes(current.stage)" class="ev-primary" :disabled="saving" @click="transition('derive')">修订版本</button>
    </template>
  </EvalDrawer>
</template>

<style scoped>
.center { justify-content: center; margin-top: 12px; gap: 18px }
.ev-tabs { margin-bottom: 0 }
.prompt { white-space: pre-wrap }
.ev-error { margin-right: auto }
.el-pagination { margin-top: 14px; justify-content: flex-end }
</style>
