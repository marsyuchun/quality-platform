<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { api, action, explain, time, type Row } from '../api/client'
const props = defineProps<{ modelValue: boolean; job: Row | null; projects: Row[] }>()
const emit = defineEmits(['update:modelValue', 'saved'])
const form = reactive({ name: '', syncMode: 'INCREMENTAL', selectedProjects: [] as string[], cronExpression: '0 0 * * * ?', enabled: true, pageSize: 200 })
const busy = ref(false), error = ref(''), times = ref<number[]>([]), previewing = ref(false)
const requirementJob = computed(() => props.job?.kind === 'REQUIREMENT')
const usesUpdatedAfter = computed(() => requirementJob.value && ['INCREMENTAL', 'SELECTED'].includes(form.syncMode))
const modes = computed(() => [
  { value: 'SELECTED', name: '选择项目同步', description: requirementJob.value ? '同步指定接入项目，可设置更新时间' : '对选中的接入项目执行完整同步' },
  { value: 'FULL', name: '全量同步', description: '分页同步全部已接入项目' },
  { value: 'INCREMENTAL', name: '增量同步', description: requirementJob.value ? '按更新时间同步全部接入项目的需求' : '按修改时间与成功进度同步变更' },
])
const rollingWeek = 'LAST_7_DAYS'
const updatedAfter = ref(rollingWeek)
const weekPreview = ref(new Date())
const pickerDate = computed<Date | null>({
  get() {
    if (updatedAfter.value === rollingWeek) return weekPreview.value
    return updatedAfter.value ? new Date(updatedAfter.value) : null
  },
  set(value) { updatedAfter.value = value ? value.toISOString() : '' },
})
function resetWeek() {
  weekPreview.value = new Date(Date.now() - 7 * 24 * 60 * 60 * 1000)
  updatedAfter.value = rollingWeek
}
watch(() => props.modelValue, open => {
  if (!open || !props.job) return
  const job = props.job
  Object.assign(form, { name: job.name, syncMode: job.syncMode, selectedProjects: [...(job.selectedProjects || [])], cronExpression: job.cronExpression, enabled: job.enabled, pageSize: job.pageSize })
  resetWeek()
  updatedAfter.value = job.updatedAfter ?? rollingWeek
  error.value = ''
  times.value = []
  preview()
})
async function preview() { previewing.value = true; await action(async () => { times.value = (await api.post('/jobs/cron-preview', { expression: form.cronExpression })).data.times }); previewing.value = false }
async function save() {
  if (!props.job) return
  error.value = ''; if (props.job.kind !== 'PROJECT' && form.syncMode === 'SELECTED' && !form.selectedProjects.length) { error.value = '请选择至少一个接入项目'; return }
  busy.value = true
  try {
    const payload = usesUpdatedAfter.value ? { ...form, updatedAfter: updatedAfter.value } : form
    await api.put(`/jobs/${props.job.id}`, payload)
    emit('update:modelValue', false)
    emit('saved')
  } catch (e) { error.value = explain(e) } finally { busy.value = false }
}
</script>
<template><el-dialog :model-value="modelValue" @update:model-value="emit('update:modelValue', $event)" title="配置云效任务" width="920px" class="job-config-dialog" destroy-on-close>
  <p class="dialog-subtitle">{{ job?.name }} · 配置项目范围、同步方式与执行计划</p><el-alert v-if="error" :title="error" type="error" :closable="false" />
  <el-form label-position="top" @submit.prevent="save"><el-form-item label="任务名称" required><el-input v-model="form.name" maxlength="128" /></el-form-item>
    <template v-if="job?.kind !== 'PROJECT'"><el-form-item label="同步方式" required><div class="mode-options" role="radiogroup" aria-label="同步方式"><button v-for="mode in modes" :key="mode.value" type="button" role="radio" :aria-checked="form.syncMode === mode.value" :class="['mode-card', { selected: form.syncMode === mode.value }]" @click="form.syncMode = mode.value"><span class="mode-indicator">{{ form.syncMode === mode.value ? '●' : '○' }}</span><strong>{{ mode.name }}</strong><small>{{ mode.description }}</small></button></div></el-form-item>
      <el-form-item v-if="form.syncMode === 'SELECTED'" label="选择接入项目" required><el-select v-model="form.selectedProjects" multiple filterable placeholder="仅可选择已接入且可访问的项目"><el-option v-for="project in projects" :key="project.id" :value="project.id" :label="project.name" /></el-select></el-form-item>
      <div v-else class="scope-summary">项目范围：全部已接入项目 · 当前 {{ projects.length }} 个。新接入或重新接入的项目自动建立完整基线。</div>
      <el-form-item v-if="usesUpdatedAfter" label="更新时间">
        <el-date-picker v-model="pickerDate" type="datetime" format="YYYY-MM-DD HH:mm:ss" clearable
          aria-label="更新时间" placeholder="不限，全量同步" />
        <el-button link type="primary" class="reset-week" :disabled="updatedAfter === rollingWeek" @click="resetWeek">恢复最近一周</el-button>
        <p class="field-help">
          <template v-if="updatedAfter === rollingWeek">每次执行同步最近一周更新的需求，清空后全量同步。</template>
          <template v-else-if="updatedAfter">每次执行同步晚于所选时间更新的需求，清空后全量同步。</template>
          <template v-else>已清空更新时间，每次执行全量同步。</template>
          首次同步、重新接入或补采字段时会全量同步。
        </p>
      </el-form-item>
      <p v-if="job?.kind === 'RELATION'" class="field-help">关联任务与缺陷合并扫描；即使需求未修改，也会重新检查关联和目标工作项状态。</p>
    </template><div v-else class="notice compact">获取当前 Token 可访问的项目，刷新到项目管理；新增项目默认不接入。</div>
    <div class="form-grid"><el-form-item label="每页数量"><el-input-number v-model="form.pageSize" :min="1" :max="200" controls-position="right" /><p class="field-help">1–200 条，大项目自动分页</p></el-form-item><el-form-item label="时区"><el-input model-value="Asia/Shanghai" disabled /></el-form-item></div>
    <el-form-item label="Cron 表达式" required><div class="cron-input"><el-input v-model="form.cronExpression" placeholder="0 0 * * * ?" maxlength="120" /><el-button :loading="previewing" @click="preview">预览执行时间</el-button></div><div class="cron-presets"><span>常用计划</span><el-button text size="small" @click="form.cronExpression = '0 0 * * * ?'; preview()">每小时</el-button><el-button text size="small" @click="form.cronExpression = '0 0/30 * * * ?'; preview()">每 30 分钟</el-button><el-button text size="small" @click="form.cronExpression = '0 0 2 * * ?'; preview()">每天 02:00</el-button></div><p class="field-help">Quartz 六字段格式：秒 分 时 日 月 周。相同表达式的任务按项目发现 → 需求 → 关联顺序执行。</p></el-form-item>
    <div v-if="times.length" class="cron-preview"><span>未来 5 次执行</span><div v-for="value in times" :key="value">{{ time(value) }}</div></div>
    <div class="schedule-toggle"><div><strong>启用定时调度</strong><p class="field-help">关闭后仍可手动执行任务</p></div><el-switch v-model="form.enabled" active-text="已启用" inactive-text="已暂停" /></div>
  </el-form><template #footer><el-button @click="emit('update:modelValue', false)">取消</el-button><el-button type="primary" :loading="busy" @click="save">保存配置</el-button></template>
</el-dialog></template>

<style scoped>
.reset-week { margin-left: 12px; }
</style>
