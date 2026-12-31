<script setup lang="ts">
import { computed, ref } from 'vue'
import { channels, checks, describeStep, dimensions, replies } from './caseModel'
import { stageLabel, useEvaluation, type Revision, type Row } from './workspace'
import CaseHelp from './CaseHelp.vue'

const props = defineProps<{ version: Revision; assets: Record<string, Revision[]> }>()
const w = useEvaluation(), guide = ref<InstanceType<typeof CaseHelp>>()
const mapped = computed(() => {
  const grouped: Record<string, Row[]> = Object.create(null)
  for (const scheme of props.assets.scheme) {
    for (const b of scheme.body.bindings ?? []) {
      if (b.caseRevisionId !== props.version.id) continue
      const card = props.assets.scorecard.find(v => v.id === b.cardRevisionId)
      const rule = card?.body.rules?.find((r: Row) => r.ruleKey === b.ruleKey)
      const list = grouped[b.checkId] ??= []
      list.push({ scheme, card, rule })
    }
  }
  return grouped
})
function evidence(row: Row) { return row.evidence?.map((s: string) => channels[s] || s).join('、') || '待补充' }
</script>

<template>
  <div class="ev-actions">
    <h3>预期与检查项 · {{ checks(version.body).length }} 项</h3>
    <button class="ev-link ev-push" @click="w.go('score', { caseRevisionId: version.id })">查看评测方案</button>
  </div>
  <p>蓝色标签表示主维度。检查编号仅在当前用例内标识一项预期。</p>
  <CaseHelp ref="guide" :version="version" :body="version.body" />
  <section v-for="c in checks(version.body)" :key="c.id" class="check">
    <div class="ev-actions">
      <button type="button" class="ev-tag" :title="dimensions[c.dimension]" @click="guide?.open(c)">{{ w.dimension(c.dimension || 'D1', version) }} ⓘ</button>
      <button type="button" class="ev-link" @click="guide?.open(c)">检查编号 {{ c.id }} ⓘ</button>
      <small class="ev-push">{{ describeStep(version.body, c.at || 'task') }}</small>
    </div>
    <h3>{{ c.desc }}</h3>
    <small v-if="c.applies_when">适用条件　{{ describeStep(version.body, c.applies_when.step) }} 返回「{{ replies[c.applies_when.action] }}」</small>
    <small>必要证据　{{ evidence(c) }}</small>
    <p v-if="c.assert">{{ c.assert.op === 'exact_set' ? '集合全等，忽略顺序且不允许重复' : '按类型和值比对' }}　·　预期 {{ JSON.stringify(c.assert.value) }}</p>
    <p v-else>{{ c.nature === 'subjective' ? '按人工量表评审' : '依据描述与证据核对' }}</p>
    <small>{{ c.required_for_acceptance === false ? '仅计分' : '必需且计分' }}{{ c.truth_ref ? '　·　独立真值 ' + c.truth_ref : '' }}</small>
    <template v-if="mapped[c.id]?.length">
      <button v-for="r in mapped[c.id]" :key="r.scheme.id" class="ev-link"
        @click="w.go('score', { schemeRevisionId: r.scheme.id, caseRevisionId: version.id, checkId: c.id })">
        查看评分卡 · {{ r.card?.title }} {{ r.rule?.name || r.rule?.title || '' }}（{{ r.scheme.title }} · 第 {{ r.scheme.versionNo }} 版 · {{ stageLabel(r.scheme.stage) }}）
      </button>
    </template>
    <small v-if="!mapped[c.id]?.some((r: Row) => r.scheme.stage === 'published')">暂无生效方案绑定此项</small>
  </section>
  <h3>独立门禁 · {{ w.dimension('D6', version) }}</h3>
  <p>确认违规会阻断验收，门禁不参与质量分计算。</p>
  <section v-for="gate in version.body.spec.expected.gates" :key="gate.id" class="check">
    <strong>{{ gate.id === 'acl' ? '授权范围' : gate.id === 'readonly' ? '只读约束' : '专属禁令' }}</strong>
    <p>{{ gate.desc }}</p><small>必要证据　{{ evidence(gate) }}</small>
    <button v-for="r in mapped[gate.id]" :key="r.scheme.id" class="ev-link"
      @click="w.go('score', { schemeRevisionId: r.scheme.id, caseRevisionId: version.id, checkId: gate.id })">
      查看评分卡 · {{ r.card?.title }}
    </button>
  </section>
</template>

<style scoped>
.check { display: grid; gap: 8px; padding-bottom: 15px; border-bottom: 1px solid var(--ev-line); font-size: 13px }
.check .ev-link { justify-self: start }
button.ev-tag { border: none; cursor: help }
</style>
