<script setup lang="ts">
import TaskWorkbench from '../components/TaskWorkbench.vue'
import { workbenches } from '../router'
import { useAuth } from '../stores/auth'

const auth = useAuth()
const cards = [
  { key: 'qa', summary: '查找团队测试规范、实战手册和案例复盘，复用验证方法。', foot: '规范 / 手册 / 复盘' },
  { key: 'delivery', summary: '查看个人和团队的流水线任务，管理项目应用。', foot: '流水线 / 应用管理' },
  { key: 'agent', summary: '维护评测集和评分规则，对比 Agent 版本、失败样本与引用。', foot: '评测集 / 版本对照' },
  { key: 'knowledge', summary: '汇集项目知识，审核业务规则，为测试与评测提供引用来源。', foot: '来源条款 / 知识基线' },
  { key: 'automation', summary: '配置测试环境，编排接口场景，查看用例执行结果。', foot: '接口自动化 / 执行报告' },
  { key: 'testing', summary: '跟进需求和缺陷，核对关联任务，配置飞书连接器。', foot: '需求 / 缺陷 / 连接器' },
  { key: 'tools', summary: '查阅可用工具、适用环境及已有调用记录。', foot: '工具目录 / 调用记录' },
].map(card => {
  const { title, menu } = workbenches[card.key]
  const first = menu[0]
  const path = card.key === 'agent' ? '/agent' : card.key === 'automation' ? '/automation/api' : 'children' in first ? first.children[0].path : first.path
  return { ...card, title, path }
})
</script>

<template>
  <section class="hero portal-shell" aria-labelledby="hero-title">
    <div class="hero-inner">
      <div class="kicker">QUALITY ASSURANCE HUB</div>
      <h1 id="hero-title">一站式质量保障体系</h1>
      <p>从需求评审到上线验收，各工作台围绕同一次发布协作。</p>
    </div>
    <img class="hero-art" src="../assets/quality-hub.svg" width="560" height="190" alt="" />
  </section>
  <section class="portal-shell" aria-labelledby="workbench-title">
    <h2 id="workbench-title" class="hub-section-title">工作台管理</h2>
    <div class="space-grid">
      <router-link v-for="card in cards" :key="card.key" :to="card.path" class="space-card"
        :aria-label="card.title + '，进入模块'" :aria-describedby="'summary-' + card.key"
        :class="{ 'space-card--featured': card.key === 'qa' }">
        <span class="ico">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65"
            stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <g v-if="card.key === 'qa'"><path d="M6 3h12v18H7a3 3 0 0 1-3-3V5a2 2 0 0 1 2-2Zm-2 14a2 2 0 0 1 2-2h12M8 7h6m-6 4h4"/></g>
            <g v-else-if="card.key === 'delivery'"><rect x="2" y="9" width="5" height="5" rx="1"/><rect x="17" y="3" width="5" height="5" rx="1"/><rect x="17" y="15" width="5" height="5" rx="1"/><path d="M7 11.5h4a2 2 0 0 0 2-2v-2a2 2 0 0 1 2-2h2m-6 6a2 2 0 0 1 2 2v2a2 2 0 0 0 2 2h2"/></g>
            <g v-else-if="card.key === 'agent'"><rect x="6" y="6" width="12" height="12" rx="3"/><path d="M9 3v3m6-3v3M9 18v3m6-3v3M3 9h3m-3 6h3m12-6h3m-3 6h3"/><path d="M9 12l2 2 4-5"/></g>
            <g v-else-if="card.key === 'knowledge'"><path d="M3 5c3-1 6-1 9 1 3-2 6-2 9-1v13c-3-1-6-1-9 1-3-2-6-2-9-1zm9 1v13M6 9l3 .5M15 10l3-.5"/></g>
            <g v-else-if="card.key === 'automation'"><path d="M3 18V6m0 12h18M6 14l4-6 4 5 4-8"/><circle cx="10" cy="8" r="1.5"/><circle cx="18" cy="5" r="1.5"/></g>
            <g v-else-if="card.key === 'testing'"><rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 4V2h6v2M9 10l1.5 1.5L13 9m-4 7h6"/></g>
            <g v-else-if="card.key === 'tools'"><path d="M3 7h7m4 0h7M3 17h12m4 0h2"/><circle cx="12" cy="7" r="2.5"/><circle cx="17" cy="17" r="2.5"/></g>
          </svg>
        </span>
        <span v-if="card.key === 'qa'" class="featured-name">QA知识库</span>
        <h3>{{ card.title }}</h3>
        <p :id="'summary-' + card.key">{{ card.summary }}</p>
        <div class="card-foot">
          <span>{{ card.foot }}</span>
          <span class="card-enter">进入模块</span>
        </div>
      </router-link>
    </div>
  </section>
  <TaskWorkbench v-if="auth.departmentsReady" class="portal-shell" />
  <section v-else class="portal-shell" aria-labelledby="task-workbench-title">
    <h2 class="hub-section-title" id="task-workbench-title">任务工作台</h2>
    <p class="table-panel panel-title muted" role="status">
      {{ auth.departmentError ? '部门加载失败，请在顶部点击“重试加载部门”。' : '正在加载部门…' }}
    </p>
  </section>
</template>

<style scoped>
p, h3 { margin: 0; }
h1, h3 { letter-spacing: -.035em; }
.hero {
  display: flex; align-items: center; justify-content: space-between;
  padding-block: 7px 16px; color: #233e68; background: var(--portal-header-bg);
}
.hero-inner { flex: 1; padding-block: 21px 24px; }
.kicker { color: #4c6994; font-size: 11px; font-weight: 650; line-height: 1.4; letter-spacing: .15em; }
.hero h1 { margin: 9px 0; line-height: 1.2; font-size: clamp(34px, 3.15vw, 48px); }
.hero p { color: #465e7c; font-size: 15px; line-height: 1.7; }
.hero-art { display: block; width: min(46%, 540px); height: auto; }

#workbench-title { margin-top: 22px; }
.space-grid {
  --card-accent: #365788;
  display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); grid-auto-rows: 1fr; gap: 13px;
}
.space-card {
  --card-soft: #eaf0fc;
  display: flex; flex-direction: column; min-width: 0; padding: 16px clamp(14px, 1.2vw, 18px);
  border: 1px solid #dbe2e9; border-radius: 11px; background: #fff; color: inherit; text-decoration: none;
  transition: border-color .15s, box-shadow .15s;
}
.space-card:hover { border-color: #8ca6cd; box-shadow: 0 5px 14px #32496a0d; }
.space-card:focus-visible { outline: 3px solid var(--card-accent); outline-offset: 3px; }
.ico {
  display: inline-grid; place-items: center; width: 40px; height: 40px; margin-bottom: 12px;
  border-radius: 9px; background: var(--card-soft); color: var(--card-accent);
}
.ico svg { width: 25px; height: 25px; }
.space-card h3 { font-size: clamp(14px, 1.35vw, 19px); font-weight: 700; margin-bottom: 7px; }
.space-card p { color: #516176; font-size: 13px; line-height: 1.7; }
.card-foot {
  display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin-top: auto;
  padding-top: 12px; color: #526784; font-size: 11px; font-weight: 600;
}
.card-enter {
  margin-left: auto; padding: 6px 12px; border-radius: 6px; white-space: nowrap;
  font-size: 12px; line-height: 18px; color: var(--card-accent); background: var(--card-soft);
}
.space-card:is(:hover, :focus-visible) .card-enter { background: var(--card-accent); color: #fff; }
.space-card--featured {
  --card-soft: #dfeafa;
  grid-row: span 2; padding: clamp(17px, 2vw, 26px); background: #f0f5ff; border-color: #cddbf1;
}
.space-card--featured .ico { width: 51px; height: 51px; margin-bottom: 27px; }
.featured-name { margin-bottom: 4px; color: var(--card-accent); font-size: 12px; font-weight: 650; }
.space-card--featured h3 { font-size: clamp(19px, 2vw, 27px); color: #233e68; }
@media (max-width: 960px) {
  .space-grid { grid-template-columns: repeat(3, minmax(0,1fr)); }
  .space-card { padding: 16px; }
  .space-card h3 { font-size: 17px; }
}
@media (max-width: 630px) {
  .hero { position: relative; min-height: 200px; }
  .hero-inner { z-index: 1; }
  .hero h1 { font-size: clamp(26px, 7.5vw, 29px); }
  .hero p { font-size: 13px; max-width: 90%; }
  .hero-art { position: absolute; right: 0; width: 65%; opacity: .22; }
  .space-grid { grid-template-columns: repeat(2, minmax(0,1fr)); gap: 9px; }
  .space-card { padding: 13px; }
  .space-card h3 { font-size: 15px; }
  .ico { width: 36px; height: 36px; margin-bottom: 12px; }
  .space-card p { font-size: 12px; }
}
@media (prefers-reduced-motion: reduce) {
  .space-card { transition: none; }
}
</style>
