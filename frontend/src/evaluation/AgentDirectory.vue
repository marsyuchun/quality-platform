<script setup lang="ts">
import { computed, ref } from 'vue'
import type { Agent } from './model'
const props = defineProps<{ agents: Agent[]; selected: string }>()
const emit = defineEmits<{ select: [id: string] }>()
const keyword = ref('')
const filtered = computed(() => props.agents.filter(a =>
  (a.name + ' ' + a.agentKey).toLowerCase().includes(keyword.value.trim().toLowerCase())))
</script>

<template>
  <section class="ev-panel directory">
    <div class="ev-toolbar"><h2>部门智能体</h2><span class="ev-tag">{{ filtered.length }}</span></div>
    <input v-model="keyword" type="search" aria-label="搜索智能体" placeholder="搜索名称或标识" />
    <nav aria-label="智能体档案列表">
      <p v-if="!filtered.length" class="ev-empty">没有匹配的智能体</p>
      <button v-for="a in filtered" :key="a.id" :aria-pressed="a.id === selected" @click="emit('select',a.id)">
        <b>{{ a.name }}</b>
        <small>{{ a.versionNo || '版本待维护' }}</small>
      </button>
    </nav>
  </section>
</template>

<style scoped>
.directory { padding: 16px 14px; margin: 0 }
input { width: 100%; margin-bottom: 12px }
nav { max-height: max(230px, 100dvh - 350px); overflow-y: auto }
nav button { display: block; width: 100%; border: 1px solid transparent; color: #28364b; text-align: left; background: #fff; border-radius: 10px; padding: 12px; cursor: pointer; overflow-wrap: anywhere }
nav button:hover { background: #f6f9ff }
nav button[aria-pressed=true] { background: #edf4ff; color: #2157c6; border-color: #cddefd }
@media(max-width:1020px) { nav { max-height: 145px } }
</style>
