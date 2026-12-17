import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import { useAuth } from '../stores/auth'

export const homePath = '/home'

type NavigationPage = {
  title: string
  path: string
  description: string
  adminOnly?: boolean
}
type MenuItem = NavigationPage | { title: string; children: NavigationPage[] }
type Workbench = { title: string; menu: MenuItem[] }

export const workbenches: Record<string, Workbench> = {
  delivery: {
    title: '全链路智能测试',
    menu: [
      { title: '流水线管理', children: [
        { title: '我的任务', path: '/pipelines/mine', description: '查看我的流水线任务' },
        { title: '团队任务', path: '/pipelines/team', description: '查看团队的流水线任务' },
      ] },
      { title: '应用管理', path: '/applications', description: '管理应用与所属项目' },
    ],
  },
  testing: {
    title: '测试管理',
    menu: [
      { title: '需求管理', children: [
        { title: '全部需求', path: '/requirements', description: '查看授权项目的需求、关联任务和缺陷' },
        { title: '任务跟进', path: '/requirements/follow', description: '按当前项目保存的查询条件跟进需求' },
      ] },
      { title: '缺陷管理', path: '/defects', description: '查看项目缺陷与处理进展' },
      { title: '连接器管理', children: [
        { title: '飞书连接器', path: '/connectors/feishu', description: '配置飞书应用与指定表格', adminOnly: true },
      ] },
    ],
  },
  system: {
    title: '系统管理',
    menu: [
      { title: '用户管理', path: '/system/users', description: '管理账号、角色和用户状态', adminOnly: true },
      { title: '角色管理', path: '/system/roles', description: '管理业务角色和职责' },
      { title: '部门管理', path: '/system/departments', description: '维护用户可选的部门', adminOnly: true },
      { title: '项目管理', path: '/system/projects', description: '查看项目编号与同步时间' },
    ],
  },
  qa: {
    title: '测试知识库',
    menu: [
      { title: '测试规范', path: '/qa-knowledge', description: '从需求条款到回归证据的核对要点' },
      { title: '实战手册', path: '/qa-knowledge/guide', description: '在测试管理中跟进需求和缺陷' },
      { title: '案例复盘', path: '/qa-knowledge/review', description: '用相似枚举反例检查精确筛选' },
    ],
  },
  agent: {
    title: 'Agent评测中心',
    menu: [{ title: '评测实验', path: '/agent', description: '对比候选版本与基线的任务表现' }],
  },
  knowledge: {
    title: '知识库',
    menu: [{ title: '项目知识', path: '/knowledge', description: '管理项目规则、来源条款和知识版本' }],
  },
  automation: {
    title: '自动化与压测',
    menu: [
      { title: '接口自动化', children: [
        { title: '场景管理', path: '/automation/api/scenes', description: '按顺序编排已生效的接口用例' },
        { title: '用例维护', path: '/automation/api/cases', description: '维护请求参数，评审和发布用例版本' },
        { title: '执行管理', path: '/automation/api', description: '选择一个环境执行场景，按执行 ID 查看结果' },
        { title: '服务管理', path: '/automation/api/services', description: '维护服务在不同环境中的域名与参数' },
      ] },
      { title: 'UI自动化', path: '/automation/ui', description: '计划支持编排页面操作、设置断言和回放用户流程' },
      { title: '定时任务', path: '/automation/schedules', description: '计划支持按环境和执行周期调度自动化场景' },
      { title: '执行报告', path: '/automation/reports', description: '查看场景执行记录和用例结果' },
    ],
  },
  tools: {
    title: '测试工具',
    menu: [{ title: '工具目录', path: '/tools', description: '查看测试工具与可用环境' }],
  },
}

export function visibleMenu(workbench: Workbench, admin: boolean): MenuItem[] {
  const visible = (page: NavigationPage) => admin || !page.adminOnly
  return workbench.menu.flatMap<MenuItem>(item => {
    if (!('children' in item)) return visible(item) ? [item] : []
    const children = item.children.filter(visible)
    return children.length ? [{ ...item, children }] : []
  })
}

const workspace = () => import('../views/WorkspaceView.vue')
const home = () => import('../views/HomeView.vue')
const pipeline = () => import('../views/PipelineView.vue')
const requirements = () => import('../views/RequirementsView.vue')
const guide = () => import('../views/TestingGuide.vue')
const components: Record<string, () => Promise<{ default: import('vue').Component }>> = {
  '/pipelines/mine': pipeline,
  '/pipelines/team': pipeline,
  '/automation/api': () => import('../views/ApiAutomationView.vue'),
  '/automation/api/scenes': () => import('../views/ApiAutomationView.vue'),
  '/automation/api/cases': () => import('../views/ApiAutomationView.vue'),
  '/automation/api/services': () => import('../views/ApiAutomationView.vue'),
  '/automation/reports': () => import('../views/ApiAutomationView.vue'),
  '/connectors/feishu': () => import('../views/ConnectorsView.vue'),
  '/system/projects': () => import('../views/ProjectsView.vue'),
  '/system/users': () => import('../views/UsersView.vue'),
  '/system/roles': () => import('../views/RolesView.vue'),
  '/system/departments': () => import('../views/DepartmentsView.vue'),
  '/requirements': requirements,
  '/requirements/follow': requirements,
  '/defects': () => import('../views/DefectsView.vue'),
  '/qa-knowledge': guide,
  '/qa-knowledge/guide': guide,
  '/qa-knowledge/review': guide,
}

const pages: RouteRecordRaw[] = Object.entries(workbenches).flatMap(([workbench, { menu }]) =>
  menu.flatMap(item => {
    const entries = 'children' in item ? item.children : [item]
    return entries.map(({ title, path, description, adminOnly }) => ({
      path,
      component: components[path] || workspace,
      meta: { workbench, title, description, adminOnly, group: 'children' in item ? item.title : undefined },
    }))
  }),
)

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/login', component: () => import('../views/LoginView.vue'), meta: { public: true } },
    { path: '/password', component: () => import('../views/PasswordView.vue') },
    { path: '/', redirect: homePath },
    { path: homePath, component: home, meta: { title: '质量门户' } },
    { path: '/automation', redirect: '/automation/api' },
    { path: '/system/configuration', redirect: '/connectors/feishu' },
    ...pages,
    { path: '/:pathMatch(.*)*', redirect: homePath },
  ],
  scrollBehavior: () => ({ top: 0 }),
})

router.beforeEach(async to => {
  const auth = useAuth()
  if (!auth.initialized) {
    // Only prefetch code. Data requests still require a valid session.
    if (to.path === homePath) void home().catch(() => {})
    await auth.load()
    if (!auth.initialized) return false
  }
  if (!auth.user && !to.meta.public) return '/login'
  if (auth.user?.mustChangePassword && to.path !== '/password') return '/password'
  if (auth.user && to.path === '/login') return homePath
  if (auth.user && !auth.user.adminFlag && to.meta.adminOnly) return homePath
})

router.afterEach((to, _from, failure) => {
  if (failure) return
  document.title = to.meta.title ? String(to.meta.title) + ' · QA Diamond' : 'QA Diamond'
})
