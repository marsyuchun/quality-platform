<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ElAlert, ElButton, ElEmpty, ElTag } from 'element-plus'
import 'element-plus/es/components/alert/style/css'
import 'element-plus/es/components/button/style/css'
import 'element-plus/es/components/empty/style/css'
import 'element-plus/es/components/tag/style/css'
import { getSystemInfo, type SystemInfo } from '../api/system'

const route = useRoute()
const info = ref<SystemInfo>()
const loading = ref(false)
const error = ref('')

async function refreshConnection() {
  loading.value = true
  error.value = ''
  info.value = undefined
  try {
    info.value = await getSystemInfo()
  } catch {
    error.value = '暂时无法连接后端服务，请检查后端是否启动。'
  } finally {
    loading.value = false
  }
}

onMounted(refreshConnection)
</script>

<template>
  <div class="breadcrumb">QA Diamond / {{ route.meta.title }}</div>
  <header class="page-heading">
    <div><h1>{{ route.meta.title }}</h1><p>{{ route.meta.description }}</p></div>
    <el-tag effect="plain" type="info">规划中</el-tag>
  </header>

  <section class="connection-panel" aria-labelledby="connection-title">
    <div class="panel-heading">
      <h2 id="connection-title">服务连接</h2>
      <el-button :loading="loading" @click="refreshConnection">检查连接</el-button>
    </div>
    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon role="status" />
    <div v-else-if="info" class="connection-content" role="status">
      <el-tag type="success" effect="light">后端已连接</el-tag>
      <span>{{ info.application }} · {{ info.version }}</span>
      <span>Java {{ info.javaVersion }}</span>
      <span>{{ info.databaseEnabled ? 'MySQL 模式' : '本地模式 · H2 持久化数据库' }}</span>
    </div>
    <p v-else role="status" class="muted">正在检查服务连接…</p>
  </section>

  <section class="content-panel">
    <el-empty :description="route.path.startsWith('/pipelines/') ? '暂无流水线' : '功能规划中'">
      <p class="empty-caption">本期先建设云效定时同步与系统管理，此模块保留入口。</p>
    </el-empty>
  </section>
</template>
