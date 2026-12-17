<script setup lang="ts">
import { computed } from 'vue'
import { requirementFieldValue } from '../api/requirementFields'

const props = withDefaults(defineProps<{ value: unknown; dataType?: string; depth?: number }>(), { dataType: 'TEXT', depth: 0 })
const entries = computed(() => props.value && typeof props.value === 'object' && !Array.isArray(props.value)
  ? Object.entries(props.value) : [])
const scalar = computed(() => {
  if (props.value === null || props.value === undefined) return '空值'
  if (props.value === '') return '空字符串'
  return requirementFieldValue(props.value, props.dataType)
})
</script>

<template>
  <span v-if="Array.isArray(value) && !value.length" class="empty-value">[]</span>
  <ol v-else-if="Array.isArray(value)" class="field-array">
    <li v-for="(item, index) in value" :key="index"><WorkitemFieldValue :value="item" :data-type="dataType" :depth="depth + 1" /></li>
  </ol>
  <span v-else-if="value !== null && typeof value === 'object' && !entries.length" class="empty-value">{}</span>
  <details v-else-if="entries.length" class="field-object" :open="depth === 0">
    <summary>{{ entries.length }} 个字段</summary>
    <dl>
      <template v-for="[key, item] in entries" :key="key">
        <dt>{{ key }}</dt><dd><WorkitemFieldValue :value="item" :depth="depth + 1" /></dd>
      </template>
    </dl>
  </details>
  <span v-else class="field-scalar">{{ scalar }}</span>
</template>

<style scoped>
.field-scalar { white-space: pre-wrap; overflow-wrap: anywhere; }
.empty-value { color: var(--el-text-color-secondary); }
.field-array { margin: 0; padding-left: 22px; }
.field-array li + li { margin-top: 8px; }
.field-object { min-width: 0; }
.field-object summary { cursor: pointer; color: var(--el-color-primary); }
.field-object dl { display: grid; grid-template-columns: minmax(90px, 26%) minmax(0, 1fr); gap: 8px 12px; margin: 10px 0 0; }
.field-object dt { color: var(--el-text-color-secondary); overflow-wrap: anywhere; }
.field-object dd { margin: 0; min-width: 0; }
@media (max-width: 600px) { .field-object dl { grid-template-columns: minmax(0, 1fr); gap: 4px; } .field-object dd { padding-left: 12px; margin-bottom: 8px; } }
</style>
