<script setup lang="ts">
import { onScopeDispose, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { time } from '../api/client'
import { useAuth } from '../stores/auth'
import { accessModes, errorText, evaluationClient, useEvaluation, versionFormat, type Row } from './workspace'
import AssetWorkspace from './AssetWorkspace.vue'
import EvalDrawer from './EvalDrawer.vue'

const auth = useAuth(), w = useEvaluation(), route = useRoute()
const tab = ref(route.query.tab === 'version' ? 1 : route.query.tab === 'environment' ? 2 : 0)
const rows = ref<Row[]>([]), filter = ref('')
const controller = new AbortController()
onScopeDispose(() => controller.abort())
const client = evaluationClient(w.departmentId, controller.signal)
const open = ref(false), number = ref(''), reason = ref(''), error = ref(''), note = ref('')
const busy = ref(false), loading = ref(false), failed = ref('')
async function history() {
  loading.value = true
  failed.value = ''
  try { rows.value = await client.all('/agents/' + w.agentId + '/versions') }
  catch (e) { if (!controller.signal.aborted) failed.value = errorText(e) }
  finally { loading.value = false }
}
watch(tab, selected => { if (selected === 1) void history() }, { immediate: true })
function edit() {
  number.value = w.agent.versionNo || ''
  reason.value = error.value = ''
  open.value = true
}
async function save() {
  if (busy.value) return
  const versionNo = number.value.trim()
  if (!versionFormat.test(versionNo)) { error.value = '请检查版本号格式'; return }
  busy.value = true
  try {
    const result = await client.put('/agents/' + w.agentId + '/version', { versionNo, revision: w.agent.revision, reason: reason.value.trim() })
    const changed = result.versionRevisionId !== w.agent.versionRevisionId
    Object.assign(w.agent, result)
    open.value = false
    note.value = changed ? '版本已变更。历史执行与报告保留原版本。' : '版本号未变更，未新增记录。'
    if (result.affectedBatches?.length) note.value += ' 需重新预检的批次有 ' + result.affectedBatches.join('、')
    filter.value = ''
    await history()
  } catch (e) { error.value = errorText(e) }
  finally { busy.value = false }
}
async function updateConfig() {
  await w.run(async () => Object.assign(w.agent, await client.get('/agents/' + w.agentId)))
}
</script>

<template>
  <section class="ev-panel">
    <div class="ev-toolbar">
      <h2>{{ w.agent.name }}</h2>
      <span :class="['ev-tag', w.agent.configured ? 'ok' : 'warn']">{{ w.agent.configured ? '已配置' : '待配置' }}</span>
      <button class="ev-button ev-push" @click="w.go('home')">进入评测总览</button>
    </div>
    <div class="ev-tabs">
      <button v-for="(name,i) in ['智能体档案','版本号','环境与取证']" :key="name" :class="{ active: tab === i }" @click="tab = i">{{ name }}</button>
    </div>
    <div v-if="tab === 0" class="ev-stack">
      <dl class="ev-list">
        <dt>归属部门</dt><dd>{{ auth.activeDepartment?.name }}</dd>
        <dt>稳定标识</dt><dd>{{ w.agent.agentKey }}</dd>
        <dt>智能体 ID</dt><dd>{{ w.agent.id }}</dd>
        <dt>创建人</dt><dd>{{ w.agent.ownerName }}</dd>
        <dt>接入方式</dt><dd>{{ accessModes[w.agent.accessMode] }} {{ w.agent.responseMode?.toUpperCase() }}</dd>
        <dt>当前版本号</dt><dd>{{ w.agent.versionNo || '未维护' }}　<button class="ev-link" @click="tab = 1">版本历史</button></dd>
      </dl>
      <p class="ev-help">同部门成员可共同维护智能体。实际调用时，业务数据范围由测试账号和授权矩阵决定。</p>
    </div>
    <div v-else-if="tab === 1" class="ev-stack">
      <div class="ev-actions">
        当前版本号 <strong>{{ w.agent.versionNo || '待维护' }}</strong>
        <button class="ev-primary ev-push" @click="edit">维护版本号</button>
      </div>
      <p v-if="note" role="status" class="ev-help">{{ note }}</p>
      <div class="ev-actions">
        <h3>版本历史</h3>
        <input v-model="filter" type="search" placeholder="按版本号筛选" aria-label="按版本号筛选" />
      </div>
      <p v-if="failed" class="ev-error">{{ failed }} <button class="ev-link" @click="history">重试</button></p>
      <p v-else-if="loading" class="ev-empty">正在查询版本记录…</p>
      <p v-else-if="!rows.length" class="ev-empty">暂无版本记录，在线执行前需维护版本号。</p>
      <div v-else class="ev-scroll"><table class="ev-table">
        <thead><tr><th>版本号</th><th>前一版本</th><th>维护人 / 生效时间</th><th>变更原因</th><th>关联批次</th></tr></thead>
        <tbody>
          <tr v-for="r in rows.filter(x => x.versionNo.includes(filter.trim()))" :key="r.id">
            <td>{{ r.versionNo }} <span v-if="r.current" class="ev-tag ok">当前</span></td>
            <td>{{ r.previousVersionNo || '首次登记' }}</td>
            <td>{{ r.creatorName }}<small>{{ time(r.createdAt) }}</small></td>
            <td>{{ r.reason || '—' }}</td>
            <td><div v-if="r.batchCount" class="ev-actions">
              <button class="ev-link" @click="w.go('runs',{ versionNo: r.versionNo, versionRevisionId: r.versionRevisionId })">执行（{{ r.batchCount }}）</button>
              <button class="ev-link" @click="w.go('reports',{ versionNo: r.versionNo, versionRevisionId: r.versionRevisionId })">报告</button>
            </div><span v-else>无</span></td>
          </tr>
        </tbody>
      </table></div>
    </div>
    <AssetWorkspace v-else section="environment" @changed="updateConfig" />
    <EvalDrawer v-if="open" title="维护版本号" :busy="busy" @close="open = false">
      <p>智能体　{{ w.agent.name }}</p>
      <label>新版本号<input v-model="number" maxlength="64" placeholder="请输入版本号" />
        <small>以字母或数字开头，支持字母、数字、点、下划线、加号和短横线。</small>
      </label>
      <label>变更原因（选填）<textarea v-model="reason" maxlength="500" rows="4" /></label>
      <p class="ev-help">版本号变更后需重新预检尚未执行的在线批次。回退到曾用版本号时也会新增历史记录。</p>
      <p v-if="error" class="ev-error" role="alert">{{ error }}</p>
      <template #footer><button class="ev-button" :disabled="busy" @click="open = false">取消</button><button class="ev-primary" :disabled="busy" @click="save">保存版本号</button></template>
    </EvalDrawer>
  </section>
</template>
