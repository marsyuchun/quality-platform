<script setup lang="ts">
import { computed } from 'vue'
import { time, type Row } from '../api/client'
import WorkitemFieldValue from './WorkitemFieldValue.vue'

const props = defineProps<{ item: Row }>()
const baseFields = [
  ['serialNumber', '工作项编号'], ['category', '工作项类别'], ['projectName', '所属项目'],
  ['sourceStatus', '状态'], ['ownerName', '负责人'], ['priority', '优先级'],
  ['frontendDeveloper', '前端开发'], ['backendDeveloper', '后端开发'], ['testOwner', '测试负责人'],
  ['testSubmissionDate', '提测时间'], ['plannedFinish', '计划完成时间'],
  ['sourceModified', '云效修改时间'], ['firstSyncedAt', '平台创建时间'], ['updatedAt', '平台更新时间'],
  ['syncedAt', '平台同步时间'], ['relationsSyncedAt', '关联同步时间'],
  ['externalId', '云效唯一标识'], ['workitemTypeId', '云效工作项类型标识'], ['id', '平台工作项标识'],
] as const
const timestampKeys = new Set(['sourceModified', 'firstSyncedAt', 'updatedAt', 'syncedAt', 'relationsSyncedAt'])
const rawLabels: Record<string, string> = {
  id: '云效唯一标识', identifier: '云效唯一标识', subject: '标题', title: '标题', serialNumber: '编号',
  categoryId: '类别', workitemType: '工作项类型', workitemTypeId: '工作项类型标识',
  space: '所属项目', spaceIdentifier: '项目标识', status: '状态', assignedTo: '负责人',
  description: '描述', creator: '创建人', modifier: '修改人', gmtCreate: '创建时间', gmtModified: '修改时间',
  priority: '优先级', labels: '标签', sprint: '迭代', versions: '版本', participants: '参与人',
  trackers: '跟踪人', verifier: '验证人', updateStatusAt: '状态更新时间',
  attachments: '附件', attachment: '附件', customFields: '自定义字段', customFieldValues: '自定义字段值',
  fieldValues: '字段值', parentId: '父工作项标识', parentIdentifier: '父工作项标识',
  plannedStart: '计划开始时间', plannedFinish: '计划完成时间', finishTime: '完成时间',
}
const rawEntries = computed(() => Object.entries(props.item.rawFields || {}))
function baseValue(key: string) {
  const value = props.item[key]
  if (key === 'category') return ({ Req: '需求', Task: '任务', Bug: '缺陷' } as Row)[value] || value || '—'
  if (timestampKeys.has(key)) return time(value)
  return value == null || value === '' ? '—' : value
}
</script>

<template>
  <section class="workitem-fields" aria-label="工作项字段">
    <h3>基本信息</h3>
    <el-descriptions :column="2" border class="basic-fields">
      <el-descriptions-item v-for="[key, label] in baseFields" :key="key" :label="label">
        <WorkitemFieldValue :value="baseValue(key)" />
      </el-descriptions-item>
    </el-descriptions>
    <template v-if="item.extraColumns?.length">
      <h3>已采集扩展字段</h3>
      <el-descriptions :column="1" border>
        <el-descriptions-item v-for="field in item.extraColumns" :key="field.key" :label="field.label">
          <WorkitemFieldValue :value="item.extraFields?.[field.key]" :data-type="field.dataType" />
        </el-descriptions-item>
      </el-descriptions>
    </template>
    <h3>云效完整字段 <span class="muted">{{ rawEntries.length }} 个顶层字段</span></h3>
    <el-alert v-if="!item.rawFieldsAvailable" title="此工作项仅保存了基本信息，缺少完整字段快照。" type="warning" :closable="false" />
    <p v-else-if="!rawEntries.length" class="muted">云效返回的完整字段为空。</p>
    <dl v-else class="raw-fields">
      <template v-for="[key, value] in rawEntries" :key="key">
        <dt>{{ rawLabels[key] || key }}<small v-if="rawLabels[key]">{{ key }}</small></dt><dd><WorkitemFieldValue :value="value" /></dd>
      </template>
    </dl>
    <p class="field-note muted">展示最近一次同步保存的全部云效详情字段；对象可展开查看，附件显示云效返回的元数据。</p>
  </section>
</template>

<style scoped>
.workitem-fields h3 { font-size: 15px; margin: 24px 0 12px; }
.workitem-fields h3 .muted { font-size: 12px; font-weight: normal; margin-left: 8px; }
.basic-fields :deep(.el-descriptions__table) { table-layout: fixed; }
.basic-fields :deep(.el-descriptions__label) { width: 140px; }
.raw-fields { display: grid; grid-template-columns: minmax(150px, 24%) minmax(0, 1fr); border: 1px solid var(--el-border-color-lighter); margin: 0; }
.raw-fields > dt, .raw-fields > dd { min-width: 0; margin: 0; padding: 12px 16px; border-bottom: 1px solid var(--el-border-color-lighter); overflow-wrap: anywhere; }
.raw-fields > dt { background: var(--el-fill-color-light); color: var(--el-text-color-regular); }
.raw-fields > dt small { display: block; margin-top: 4px; color: var(--el-text-color-secondary); font-weight: normal; }
.raw-fields > dd { border-left: 1px solid var(--el-border-color-lighter); }
.raw-fields > :nth-last-child(-n+2) { border-bottom: 0; }
.field-note { font-size: 12px; line-height: 1.7; }
@media (max-width: 600px) { .raw-fields { grid-template-columns: minmax(100px, 30%) minmax(0, 1fr); } .raw-fields > dt, .raw-fields > dd { padding: 10px; } .basic-fields :deep(.el-descriptions__label) { width: auto; } }
</style>
