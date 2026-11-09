<script setup lang="ts">
import { time } from '../api/client'

defineProps<{
  state: {
    title: string
    description: string
    loading: boolean
    error: string
    feedback: string
    config: { configured?: boolean; verified?: boolean; verifiedAt?: number | null }
  }
}>()
</script>

<template>
  <section class="table-panel connector-card" v-loading="state.loading">
    <div class="panel-title">
      <h3>{{ state.title }}</h3>
      <el-tag :type="state.config.verified ? 'success' : state.config.configured ? 'warning' : 'info'">
        {{ state.loading ? '加载中' : state.config.verified ? '访问已验证' : state.config.configured ? '待验证' : '尚未配置' }}
      </el-tag>
    </div>
    <div class="connector-card-body">
      <p class="connector-description">{{ state.description }}</p>
      <el-alert v-if="state.error" :title="state.error" type="error" :closable="false" show-icon />
      <el-alert v-else-if="state.feedback" :title="state.feedback" type="success" :closable="false" show-icon />
      <slot />
      <p v-if="state.config.verifiedAt" class="help-text">最近验证：{{ time(state.config.verifiedAt) }}</p>
      <div class="connector-card-actions"><slot name="actions" /></div>
    </div>
  </section>
</template>

<style scoped>
.connector-card { margin-bottom: 0; display: flex; flex-direction: column; }
.panel-title { border-bottom: 1px solid #edf1f5; flex-wrap: wrap; gap: 8px; padding: 12px 14px; }
.panel-title h3 { margin: 0; font-size: 14px; }
.connector-card-body { padding: 14px; display: flex; flex-direction: column; flex: 1; }
.connector-description { margin: 0 0 14px; color: #63778d; line-height: 1.6; font-size: 12px; }
.help-text { margin: 16px 0 0; }
.connector-card-actions { display: flex; flex-wrap: wrap; gap: 8px; margin-top: auto; padding-top: 16px; }
.connector-card-actions :deep(.el-button + .el-button) { margin-left: 0; }
</style>
