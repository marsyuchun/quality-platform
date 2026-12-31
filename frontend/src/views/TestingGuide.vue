<script setup lang="ts">
import { useRoute } from 'vue-router'
import PageHeading from '../components/PageHeading.vue'

const route = useRoute()
const guides: Record<string, [string, string][]> = {
  '/qa-knowledge': [
    ['评审需求', '标明适用项目和版本，分别记录正常输入、边界条件、拒绝条件及预期结果。'],
    ['准备数据', '使用有权限的测试账号。为每条规则各准备一个满足条件和一个不满足条件的样本。'],
    ['核对结果', '对比需求原文和实际结果，记录版本、环境、操作步骤和可复现的异常。'],
    ['回归验收', '逐项复测原缺陷和相邻功能，记录复测结果，并标明未覆盖的场景。'],
  ],
  '/qa-knowledge/guide': [
    ['确定范围', '在全部需求中选择项目，用编号或关键词查找本次发布的需求，打开详情核对关联任务。'],
    ['跟进任务', '进入任务跟进，按负责人和状态筛选，保存当前查询条件，便于下次查看。'],
    ['复核缺陷', '打开缺陷管理，查看处理进度和关联需求，核对修复范围与提测版本。'],
  ],
  '/qa-knowledge/review': [
    ['风险', '筛选「进行中」时，模糊查询可能同时返回「测试进行中」，导致数量偏高。'],
    ['验证数据', '准备状态分别为「进行中」「测试进行中」「已完成」的需求，确保账号对这三条需求有查看权限。'],
    ['预期结果', '在任务工作台按「进行中」过滤，应仅返回第一条。选择「全部状态」后，三条都应可见。'],
  ],
}
</script>

<template>
  <PageHeading :title="String(route.meta.title)" :description="String(route.meta.description)" />
  <section class="content-panel">
    <article v-for="[title, text] in guides[route.path]" :key="title">
      <h2>{{ title }}</h2>
      <p class="muted">{{ text }}</p>
    </article>
    <nav>
      <router-link to="/requirements">全部需求</router-link>
      <router-link to="/requirements/follow">任务跟进</router-link>
      <router-link to="/defects">缺陷管理</router-link>
    </nav>
  </section>
</template>

<style scoped>
article { margin-bottom: 24px; }
nav { display: flex; gap: 20px; padding-top: 16px; border-top: 1px solid #dbe2e9; }
a { color: #254aa9; font-size: 14px; text-underline-offset: 4px; }
</style>
