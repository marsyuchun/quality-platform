<script setup lang="ts">
import { onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import type { ReportPage, Report, Scope } from '../automation/model'
import { displayTime, resultLabel, stateLabel } from '../automation/model'
import { message, useAutomation } from '../automation/useAutomation'
import { loadReport } from '../automation/workspace'
import AutomationFilters, { type AutomationQuery } from '../components/AutomationFilters.vue'
import { ElMessage } from '../ui'

const props = defineProps<{ scope: Scope; completedOnly: boolean; reload: number }>()
const emit = defineEmits<{ detail: [report: Report] }>()
const query = shallowRef<AutomationQuery>({})
const page = ref(1)
const { data, load, loading, error } = useAutomation<ReportPage>('reports', {
  items: [], total: 0, actors: [], environments: [], counts: { ALL: 0, PASSED: 0, PARTIAL: 0, FAILED: 0 },
}, () => ({
  ...props.scope, ...query.value, state: props.completedOnly ? 'COMPLETED' : query.value.state,
  page: page.value, pageSize: 20,
}))
function search(criteria: AutomationQuery) {
  query.value = criteria
  page.value = 1
  void load()
}
watch(() => props.reload, () => search(query.value), { immediate: true })
let request: AbortController | undefined
onBeforeUnmount(() => request?.abort())
async function view(id: string) {
  request?.abort()
  const { signal } = request = new AbortController()
  try {
    const report = await loadReport(props.scope, id, signal)
    if (!signal.aborted) emit('detail', report)
  } catch (cause) { if (!signal.aborted) ElMessage.error(message(cause)) }
}
</script>

<template>
  <section class="table-panel">
    <AutomationFilters :data="data" :completed-only="completedOnly" @search="search" />
    <el-alert v-if="error" :title="error" type="error" :closable="false" />
    <div class="report-scroll" v-loading="loading">
      <table v-if="data.items.length" aria-label="执行记录">
        <thead><tr>
          <th>执行 ID</th><th>场景名称</th><th>环境</th><th class="context">部门</th><th class="context">业务线</th>
          <th>涉及服务</th><th>用例数量</th><th>执行结果</th><th>成功率</th><th>执行人</th><th>执行时间</th><th>操作</th>
        </tr></thead>
        <tbody><tr v-for="r in data.items" :key="r.id">
          <td><button class="run-number" @click="view(r.id)">{{ r.executionNo }}</button></td>
          <td data-label="场景名称">{{ r.name }}</td><td data-label="环境">{{ r.environmentName }}</td>
          <td class="context">{{ r.departmentName }}</td><td class="context">{{ r.businessLineName }}</td>
          <td data-label="涉及服务"><span v-for="s in r.involvedServices" :key="s" class="service">{{ s }}</span></td>
          <td data-label="用例数量">{{ r.caseCount }}<small v-if="r.passedCount != null">通过 {{ r.passedCount }}/{{ r.caseCount }}</small></td>
          <td data-label="执行结果">
            <el-tag v-if="r.result" size="small" :type="r.result === 'PASSED' ? 'success' : r.result === 'PARTIAL' ? 'warning' : 'danger'">{{ resultLabel[r.result] }}</el-tag>
            <template v-else>—<small>{{ stateLabel[r.state] }}</small></template>
          </td>
          <td data-label="成功率">
            <template v-if="r.successRate != null">{{ r.successRate.toFixed(2) }}%
              <div class="meter"><i :class="r.result" :style="{width:r.successRate+'%'}" /></div>
            </template><template v-else>—</template>
          </td>
          <td data-label="执行人">{{ r.executor }}</td>
          <td data-label="执行时间"><time>{{ displayTime(r.startedAt) }}</time></td>
          <td><el-button link type="primary" @click="view(r.id)">查看</el-button></td>
        </tr></tbody>
      </table>
      <el-empty v-else-if="!loading" :description="completedOnly ? '没有匹配的已完成报告' : '暂无匹配的执行记录'" />
    </div>
    <el-pagination class="pagination" hide-on-single-page v-model:current-page="page" :page-size="20" :total="data.total"
      layout="prev,pager,next" @current-change="load" />
  </section>
  <p class="muted">成功率 = 通过用例数 ÷ 总用例数。按开始时间倒序排列，未完成的执行不计算成功率。</p>
</template>
<style scoped>
.report-scroll { min-height:80px; overflow:auto; container-type:inline-size }
table { width:100%; text-align:left; border-spacing:0; font-size:13px; line-height:1.65; color:#314666; font-variant-numeric:tabular-nums }
th,td { border-top:1px solid #ecf0f6; padding:14px 8px; overflow-wrap:anywhere; min-width:62px; max-width:160px }
th {font-size:12px; color:#5b7189; font-weight:500; background:#f6f9fd; padding-block:10px; white-space:nowrap}
td:first-child,th:first-child { padding-left:16px; min-width:150px }
td time { display:block; width:86px }
tr:hover td {background:#f9fbff}
.service,td small {display:block}
td small {color:#657995; white-space:nowrap}
.run-number { border:none; padding:0; background:none; color:#2856c8; font:12px/1.6 ui-monospace,monospace; cursor:pointer; text-align:left; overflow-wrap:anywhere }
.run-number:hover { text-decoration:underline }
.meter { height:4px; margin-top:4px; width:66px; background:#e8eef6; border-radius:3px; overflow:hidden }
.meter i {display:block; height:100%; background:#1dab78}
.meter .PARTIAL {background:#dc9228}
@container (max-width:1110px) { .context {display:none} }
@container (max-width:855px) {
  table,tbody,td {display:block}
  thead {display:none}
  tr {display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:12px; padding:15px; border-top:1px solid #e5ebf4}
  tr td, tr td:first-child {border:0; padding:0; min-width:0; max-width:none}
  td:first-child { grid-column:1/-1 }
  td[data-label]::before {content:attr(data-label); display:block; font-size:11px; color:#657995}
  .run-number {font-size:14px}
}
@container (max-width:500px) { tr {grid-template-columns:repeat(2,minmax(0,1fr))} }
</style>
