<script setup lang="ts">
import { onMounted, ref } from 'vue'
import PageHeading from '../components/PageHeading.vue'
import { api, action, type Row } from '../api/client'
const roles = ref<Row[]>([])
onMounted(() => action(async () => { roles.value = (await api.get('/roles')).data }))
</script>
<template><PageHeading title="角色管理" section="系统管理" description="定义团队职责，独立分配系统管理与项目访问权限" /><section class="table-panel"><div class="panel-title"><h2>业务角色</h2><span class="muted">3 类固定角色</span></div><el-table :data="roles"><el-table-column label="角色名称" prop="name" width="180" /><el-table-column label="角色标识" prop="code" width="160" /><el-table-column label="能力说明" prop="description" min-width="280" /></el-table></section><div class="notice">研发、测试、产品用于区分团队职责。<small>系统管理权限单独授予，可管理用户、项目接入、云效配置和调度任务；普通用户仅能读取被授权项目的数据。</small></div></template>
