<script setup lang="ts">
import { computed } from 'vue'
import type { Row } from '../api/client'
import { safeRequirementUrl } from '../api/workitemLinks'

const props = defineProps<{ items: Row[] }>()
const rows = computed(() => props.items.map(item => ({ ...item, sourceUrl: safeRequirementUrl(item.sourceRequirementUrl) })))
function itemTitle(row: Row) {
  if (typeof row.subject === 'string' && row.subject.trim()) return row.subject
  const category = ({ Task: '任务', Bug: '缺陷' } as Record<string, string>)[row.category] || '工作项'
  return category + '标题无法读取'
}
function relations(row: Row) {
  const types: string[] = Array.isArray(row.relationTypes) && row.relationTypes.length ? row.relationTypes : [row.relationType]
  return types.map(type => ({ PARENT: '父项', SUB: '子项', ASSOCIATED: '关联项' } as Record<string, string>)[type] || type || '—').join('、')
}
</script>

<template>
  <section aria-label="权限外关联项" class="unavailable-relations">
    <div class="detail-section-heading"><h3>权限外关联项</h3><span class="muted">{{ rows.length }} 个工作项</span></div>
    <p class="unavailable-note muted">云效未授予这些关联项的读取权限，未读取到的标题和所属项目无法展示。链接打开所属需求，可在云效查看其关联关系。</p>
    <el-table :data="rows" row-key="id">
      <el-table-column label="工作项" min-width="260"><template #default="{ row }">
        <strong class="unavailable-title">{{ itemTitle(row) }}</strong>
        <div v-if="row.serialNumber" class="cell-caption">{{ row.serialNumber }}</div>
        <div class="cell-caption">云效工作项 ID：{{ row.externalId || row.id }}</div>
      </template></el-table-column>
      <el-table-column label="与需求的关系" min-width="135"><template #default="{ row }">{{ relations(row) }}</template></el-table-column>
      <el-table-column label="读取状态" min-width="125"><template #default><el-tag type="warning">无读取权限</el-tag></template></el-table-column>
      <el-table-column label="所属需求" min-width="150"><template #default="{ row }">
        <a v-if="row.sourceUrl" :href="row.sourceUrl" target="_blank" rel="noopener noreferrer" class="source-link">查看云效需求</a>
        <span v-else class="muted">所属需求链接暂不可用</span>
      </template></el-table-column>
    </el-table>
  </section>
</template>

<style scoped>
.detail-section-heading h3 { margin: 0; font-size: 15px; }
.unavailable-note { margin: 0 0 12px; font-size: 12px; line-height: 1.7; }
.unavailable-title { font-weight: 500; white-space: pre-wrap; overflow-wrap: anywhere; }
.cell-caption { overflow-wrap: anywhere; }
.source-link { color: var(--el-color-primary); text-decoration: none; }
.source-link:hover { text-decoration: underline; }
</style>
