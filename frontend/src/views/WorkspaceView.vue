<script setup lang="ts">
import { useRoute } from 'vue-router'
import { ElEmpty, ElTag } from 'element-plus'
import 'element-plus/es/components/empty/style/css'
import 'element-plus/es/components/tag/style/css'

const route = useRoute()
</script>

<template>
  <header class="page-heading">
    <div><h1>{{ route.meta.title }}</h1><p>{{ route.meta.description }}</p></div>
    <el-tag effect="plain" type="info">规划中</el-tag>
  </header>

  <section class="content-panel">
    <el-empty description="功能规划中">
      <p class="empty-caption">此模块尚未开放。</p>
    </el-empty>
  </section>
</template>
