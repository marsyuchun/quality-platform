<script setup lang="ts">
import { computed, ref } from 'vue'
import { displayTime, stateLabel, resultLabel, type Report } from '../automation/model'
import type { CaseResult } from '../automation/runner'

const props = defineProps<{ report: Report }>()
const emit = defineEmits<{ close: [] }>()
const failuresOnly = ref(false)
function reason(c: CaseResult) {
  if (c.failure === 'TIMEOUT') return '请求超时'
  if (c.failure === 'NETWORK') return '网络、跨域或重定向错误'
  return c.actualStatus !== c.expectedStatus ? '实际状态码与预期不符' : ''
}
const cases = computed(() => props.report.results.map((c,i) => ({...c, index:i+1, reason:reason(c)}))
  .filter(c => !failuresOnly.value || c.reason))
</script>
<template>
  <el-dialog :model-value="true" title="执行快照" width="min(760px,94vw)" top="6vh" @close="emit('close')">
    <div class="snapshot">
      <h3>{{ report.name }} · {{ report.executionNo }}</h3>
      <dl>
        <div><dt>部门</dt><dd>{{ report.departmentName }}</dd></div>
        <div><dt>业务线</dt><dd>{{ report.businessLineName }}</dd></div>
        <div><dt>环境</dt><dd>{{ report.environmentName }} · V{{ report.environmentRevision }}</dd></div>
        <div><dt>执行人</dt><dd>{{ report.executor }}</dd></div>
        <div><dt>执行时间</dt><dd>{{ displayTime(report.startedAt) }}</dd></div>
        <div><dt>结束时间</dt><dd>{{ displayTime(report.finishedAt) }}</dd></div>
        <div><dt>执行结果</dt><dd>{{ report.result ? resultLabel[report.result] : stateLabel[report.state] }}</dd></div>
        <div><dt>通过 / 总数</dt><dd>{{ report.passedCount ?? '—' }} / {{ report.caseCount }}</dd></div>
        <div><dt>成功率</dt><dd>{{ report.successRate == null ? '—' : report.successRate.toFixed(2) + '%' }}</dd></div>
      </dl>
      <div class="summary">
        <b>场景 V{{ report.sceneRevision }} · {{ report.involvedServices.join('、') }}</b>
        <el-checkbox v-if="report.result && report.result !== 'PASSED'" v-model="failuresOnly">只看失败</el-checkbox>
      </div>
      <section v-for="c in cases" :key="c.caseId">
        <div class="summary">
          <strong>{{ c.index }}. {{ c.name }} · V{{ c.versionNo }}</strong>
          <el-tag v-if="report.result" size="small" :type="c.reason ? 'danger' : 'success'">{{ c.reason ? '失败' : '通过' }}</el-tag>
        </div>
        <code>{{ c.method }} {{ c.path }}</code>
        <div class="muted">{{ c.serviceName }}　预期 {{ c.expectedStatus }}　实际 {{ c.actualStatus ?? '—' }}　耗时 {{ c.durationMs == null ? '—' : c.durationMs + ' ms' }}</div>
        <div v-if="report.result && c.reason" class="failure">{{ c.reason }}</div>
      </section>
    </div>
    <template #footer><el-button @click="emit('close')">关闭</el-button></template>
  </el-dialog>
</template>
<style scoped>
.snapshot { max-height:66vh; overflow:auto; overflow-wrap:anywhere; line-height:1.8 }
h3 {margin:0}
dl {display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:10px; background:#f4f8fe; border-radius:10px; padding:12px}
dd {margin:0}
dt {color:#60728a; font-size:12px}
.summary { display:flex; gap:8px; justify-content:space-between; align-items:center; flex-wrap:wrap }
section {margin-top:10px; border-top:1px solid #e3ebf5; padding:12px 0}
code {font-size:13px; color:#344f75}
.failure {color:#b73535}
@media(max-width:620px) {dl {grid-template-columns:repeat(2,minmax(0,1fr))}}
</style>
