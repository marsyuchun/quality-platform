<script setup lang="ts">
import type { Row } from '../api/client'
import RequirementStatusTag from './RequirementStatusTag.vue'

defineProps<{ title: string; items: Row[]; emptyText: string }>()
defineEmits<{ open: [row: Row] }>()
const relationName = (value: string) => ({ PARENT: '父项', SUB: '子项', ASSOCIATED: '关联项' } as Record<string, string>)[value] || value || '—'
function relations(row: Row) {
  const types: string[] = Array.isArray(row.relationTypes) && row.relationTypes.length ? row.relationTypes : [row.relationType]
  return types.map(relationName).join('、')
}
</script>

<template>
  <section class="workitem-relations">
    <div class="detail-section-heading"><h3>{{ title }}</h3><span class="muted">{{ items.length }} 个工作项</span></div>
    <el-table :data="items" :empty-text="emptyText">
      <el-table-column label="工作项" min-width="240"><template #default="{ row }">
        <el-button link type="primary" class="workitem-link" @click="$emit('open', row)">{{ row.subject || row.serialNumber || row.externalId }}</el-button>
        <div class="cell-caption">{{ row.serialNumber || row.externalId }}</div>
      </template></el-table-column>
      <el-table-column label="项目" prop="projectName" min-width="130" />
      <el-table-column label="状态" min-width="110"><template #default="{ row }"><RequirementStatusTag :status="row.sourceStatus" /></template></el-table-column>
      <el-table-column label="负责人" min-width="100"><template #default="{ row }">{{ row.ownerName || '未分配' }}</template></el-table-column>
      <el-table-column label="与需求的关系" min-width="135"><template #default="{ row }">{{ relations(row) }}</template></el-table-column>
    </el-table>
  </section>
</template>

<style scoped>
.detail-section-heading h3 { margin: 0; font-size: 15px; }
.workitem-link { white-space: normal; text-align: left; height: auto; line-height: 1.6; }
</style>
