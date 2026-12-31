<script lang="ts">
import type { RunResult, RunState } from '../automation/model'
export type AutomationQuery = {
  q?: string; executionNo?: string; actorId?: string; environmentId?: string; state?: RunState
  result?: RunResult; from?: number; to?: number
}
</script>
<script setup lang="ts">
import { reactive, ref } from 'vue'
import type { ReportPage } from '../automation/model'

defineProps<{ data: ReportPage; completedOnly: boolean }>()
const emit = defineEmits<{ search: [criteria: AutomationQuery] }>()
const initial = () => ({ text: '', actorId: '', environmentId: '', state: undefined as RunState | undefined, from: '', to: '' })
const fields = reactive(initial())
const error = ref('')
const selected = ref<RunResult>()
const options = { ALL: '全部', PASSED: '通过', PARTIAL: '部分通过', FAILED: '失败' } as const
function search() {
  const q = fields.text.trim()
  const from = fields.from ? Date.parse(fields.from + '+08:00') : undefined
  const to = fields.to ? Date.parse(fields.to + '+08:00') + 60000 : undefined
  error.value = from && to && from >= to ? '开始时间不能晚于结束时间' : ''
  if (error.value) return
  emit('search', {
    ...(/^\d{12}-\d{4,10}$/.test(q) ? { executionNo: q } : { q: q || undefined }),
    environmentId: fields.environmentId || undefined, actorId: fields.actorId || undefined, from, to,
    result: selected.value, state: fields.state || undefined,
  })
}
function reset() {
  selected.value = undefined
  Object.assign(fields, initial())
  search()
}
</script>
<template>
  <div class="panel-title">
    <h2>{{ completedOnly ? '接口执行报告' : '执行历史' }} <small class="muted">{{ data.total }}</small></h2>
    <div class="result-filters" role="group" aria-label="按执行结果筛选">
      <button v-for="(label, key) in options" :key="key" :aria-pressed="(selected || 'ALL') === key"
        @click="selected = key === 'ALL' ? undefined : key; search()">{{ label }} {{ data.counts[key] }}</button>
    </div>
  </div>
  <form class="record-filters" @submit.prevent="search">
    <el-input v-model="fields.text" class="keyword" aria-label="搜索执行 ID、场景或服务" placeholder="搜索执行 ID、场景或服务" maxlength="100" clearable />
    <el-select v-model="fields.environmentId" aria-label="筛选环境" placeholder="全部环境" clearable filterable @change="search">
      <el-option v-for="env in data.environments" :key="env.id" :value="env.id" :label="env.name" />
    </el-select>
    <el-select v-model="fields.actorId" aria-label="筛选执行人" placeholder="全部执行人" clearable filterable @change="search">
      <el-option v-for="actor in data.actors" :key="actor.id" :value="actor.id" :label="actor.name" />
    </el-select>
    <el-select v-if="!completedOnly" v-model="fields.state" aria-label="执行状态" placeholder="全部状态" clearable @change="search">
      <el-option label="执行中" value="RUNNING" /><el-option label="已完成" value="COMPLETED" />
      <el-option label="已停止" value="STOPPED" /><el-option label="已中断" value="INTERRUPTED" />
    </el-select>
    <label>开始时间<input v-model="fields.from" type="datetime-local" /></label>
    <label>结束时间<input v-model="fields.to" type="datetime-local" /></label>
    <small class="muted">北京时间</small>
    <div><el-button type="primary" native-type="submit">搜索</el-button><el-button @click="reset">重置</el-button></div>
  </form>
  <el-alert v-if="error" type="error" :title="error" :closable="false" />
</template>
<style scoped>
.panel-title, .result-filters, .record-filters { display:flex; align-items:center; flex-wrap:wrap }
.result-filters { gap:4px }
.result-filters button { border:none; font:inherit; color:#536984; font-size:13px; background:none; border-radius:6px; padding:6px 10px; cursor:pointer }
.result-filters button[aria-pressed=true] { color:#244eac; background:#eaf1ff; font-weight:600 }
.record-filters { padding:0 18px 18px; gap:10px }
.keyword {flex:1 1 30%; min-width:220px}
.el-select { flex:1 1 16%; min-width:125px }
label { display:flex; flex-wrap:nowrap; gap:6px; font-size:13px; color:#4b607c; align-items:center }
input { width:198px; height:33px; border:1px solid #d5deeb; border-radius:6px; color:#435569; padding:0 6px; font:inherit }
.record-filters div:last-child { margin-left:auto }
@media(max-width:700px){.keyword{flex-basis:100%} label{width:100%} input{flex:1;min-width:0} .result-filters button{padding:5px}}
</style>
