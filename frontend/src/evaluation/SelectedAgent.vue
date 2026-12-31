<script setup lang="ts">
import { provideEvaluation, type Agent, type DictEntry } from './workspace'
import AgentDetail from './AgentDetail.vue'
import AssetWorkspace from './AssetWorkspace.vue'
import OverviewPanel from './OverviewPanel.vue'
import CaseCenter from './CaseCenter.vue'
import ScoringAssets from './ScoringAssets.vue'
import EvaluationRuns from './EvaluationRuns.vue'

const props = defineProps<{ agent: Agent; dictionaries: Record<string, DictEntry[]> }>()
const w = provideEvaluation(props.agent, props.dictionaries)
</script>

<template>
  <AgentDetail v-if="w.page === 'agents'" />
  <OverviewPanel v-else-if="w.page === 'home' || w.page === 'map'" />
  <AssetWorkspace v-else-if="w.page === 'coverage' || w.page === 'data'" :section="w.page" />
  <CaseCenter v-else-if="w.page === 'cases'" />
  <ScoringAssets v-else-if="w.page === 'evaluators' || w.page === 'score'" />
  <EvaluationRuns v-else />
</template>
