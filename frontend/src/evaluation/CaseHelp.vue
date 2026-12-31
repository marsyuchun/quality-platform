<script setup lang="ts">
import { ref } from 'vue'
import { describeStep, dimensions } from './caseModel'
import { useEvaluation, type Revision, type Row } from './workspace'

defineProps<{ version?: Revision; body: Row }>()
const w = useEvaluation()
const guide = ref<HTMLDetailsElement>()
const selected = ref<Row>()
function open(check: Row) {
  selected.value = check
  if (!guide.value) return
  guide.value.open = true
  guide.value.querySelector('summary')?.focus()
  guide.value.scrollIntoView({ block: 'nearest' })
}
defineExpose({ open })
</script>

<template>
  <details ref="guide" class="ev-help">
    <summary>主维度和检查编号在哪里配置？</summary>
    <p v-if="selected">
      <b>{{ body.case_id || '当前草稿' }} {{ version ? '· 第 ' + version.versionNo + ' 版' : '' }} · 检查编号 {{ selected.id }}</b>
      在{{ describeStep(body, selected.at || 'task') }}核对「{{ selected.desc || '检查内容待填写' }}」。
      主维度为「{{ w.dimension(selected.dimension || 'D1', version) }}」，{{ selected.required_for_acceptance === false ? '只计入质量分' : '影响任务验收和质量分' }}。
    </p>
    <p>主维度说明这项预期衡量什么。在「用例中心 → 编辑草稿 → 检查项」选择一个主维度，名称由「系统管理 → 字典管理 → 评测维度」维护。权重在「评测方案 → 评分规则」配置。</p>
    <p>检查编号用来定位当前用例里的一项预期。例如 c6 可能检查清单是否完整，在另一条用例里也可能检查调用参数。编号由系统分配，导入、修订和重排时保留，与分值和执行顺序无关。</p>
    <dl class="ev-list">
      <template v-for="item in w.dict('评测维度')" :key="item.code">
        <dt>{{ w.dimension(item.code, version) }}</dt><dd>{{ dimensions[item.code] }}</dd>
      </template>
    </dl>
  </details>
</template>

<style scoped>
.ev-help > * + * { margin-top: 10px }
</style>
