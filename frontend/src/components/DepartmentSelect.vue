<script setup lang="ts" generic="Value extends string | string[]">
import { computed } from 'vue'
import { ElTreeSelect } from 'element-plus'
import { useAuth, type DepartmentNode } from '../stores/auth'

const props = defineProps<{ excludeId?: string }>()
const model = defineModel<Value>({ required: true })
const multiple = computed(() => Array.isArray(model.value))
const auth = useAuth()

// Moving a department cannot make any part of its own subtree the new parent.
function omitSubtree(nodes: DepartmentNode[]): DepartmentNode[] {
  return nodes.filter(node => node.id !== props.excludeId)
    .map(node => ({ ...node, children: omitSubtree(node.children) }))
}
const options = computed(() => props.excludeId ? omitSubtree(auth.departmentTree) : auth.departmentTree)
</script>

<template>
  <ElTreeSelect v-model="model" :data="options" node-key="id" :props="{ label: 'name' }"
    popper-class="department-picker" default-expand-all check-strictly filterable
    :multiple="multiple" :clearable="multiple" :show-checkbox="multiple" :check-on-click-node="multiple"
    :reserve-keyword="false" no-match-text="没有匹配的部门" no-data-text="暂无可用部门">
    <template #default="{ data }">
      <span class="department-option" :title="data.path">{{ data.name }}</span>
    </template>
  </ElTreeSelect>
</template>

<style>
.department-picker { max-width: calc(100vw - 2rem); }
.el-tree-select__popper.department-picker .el-tree-node__content { height: auto; min-height: 34px; }
.el-tree-select__popper.department-picker .el-select-dropdown__item { height: auto; line-height: 1.5; padding-block: 6px; }
.department-picker .department-option { display: block; white-space: normal; overflow-wrap: anywhere; max-width: min(64vw, 26em); }
</style>
