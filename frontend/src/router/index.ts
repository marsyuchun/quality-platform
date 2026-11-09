import { createRouter, createWebHistory } from 'vue-router'
import WorkspaceView from '../views/WorkspaceView.vue'
import { useAuth } from '../stores/auth'

type NavigationPage = { title: string; path: string; description: string; adminOnly?: boolean }
type NavigationGroup = { title: string; children?: NavigationPage[]; path?: string; description?: string; adminOnly?: boolean }

export const navigation: NavigationGroup[] = [
  { title: '流水线管理', children: [
    { title: '我的任务', path: '/pipelines/mine', description: '查看我的流水线任务' },
    { title: '团队任务', path: '/pipelines/team', description: '查看团队的流水线任务' },
  ] },
  { title: '应用管理', path: '/applications', description: '管理应用与所属项目' },
  { title: '需求管理', path: '/requirements', description: '查看云效同步的需求、关联任务和缺陷' },
  { title: '缺陷管理', path: '/defects', description: '查看项目缺陷与处理进展' },
  { title: '定时任务', children: [
    { title: '云效任务', path: '/scheduled/yunxiao', description: '管理项目发现、需求变更和关联同步任务' },
  ] },
  { title: '连接器管理', children: [
    { title: '云效连接器', path: '/connectors/yunxiao', description: '查看读取连接和配置独立写入令牌', adminOnly: true },
    { title: '飞书连接器', path: '/connectors/feishu', description: '配置飞书应用与指定表格', adminOnly: true },
  ] },
  { title: '系统管理', children: [
    { title: '项目管理', path: '/system/projects', description: '维护云效项目与流水线接入范围' },
    { title: '用户管理', path: '/system/users', description: '管理账号、角色和用户状态', adminOnly: true },
    { title: '角色管理', path: '/system/roles', description: '研发、测试、产品及独立的系统管理权限' },
  ] },
]

const pages = navigation.flatMap<NavigationGroup>(item => item.children ?? [item])
const connectors = () => import('../views/ConnectorsView.vue')
const components: Record<string, any> = {
  '/scheduled/yunxiao': () => import('../views/JobsView.vue'),
  '/connectors/yunxiao': connectors,
  '/connectors/feishu': connectors,
  '/system/projects': () => import('../views/ProjectsView.vue'),
  '/system/users': () => import('../views/UsersView.vue'),
  '/system/roles': () => import('../views/RolesView.vue'),
  '/requirements': () => import('../views/RequirementsView.vue'),
}

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/login', component: () => import('../views/LoginView.vue'), meta: { public: true } },
    { path: '/password', component: () => import('../views/PasswordView.vue') },
    { path: '/', redirect: '/scheduled/yunxiao' },
    { path: '/system/configuration', redirect: '/connectors/yunxiao' },
    ...pages.map(page => ({
      path: page.path!,
      component: components[page.path!] || WorkspaceView,
      meta: { title: page.title, description: page.description, adminOnly: page.adminOnly },
    })),
    { path: '/:pathMatch(.*)*', redirect: '/scheduled/yunxiao' },
  ],
  scrollBehavior: () => ({ top: 0 }),
})

router.beforeEach(async to => {
  const auth = useAuth()
  if (!auth.initialized) await auth.load()
  if (!auth.user && !to.meta.public) return '/login'
  if (auth.user?.mustChangePassword && to.path !== '/password') return '/password'
  if (auth.user && to.path === '/login') return '/scheduled/yunxiao'
  if (auth.user && !auth.user.adminFlag && to.meta.adminOnly) return '/requirements'
})
