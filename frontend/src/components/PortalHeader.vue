<script setup lang="ts">
import { computed, defineAsyncComponent, onBeforeMount, onMounted, onUnmounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { action, roleName } from '../api/client'
import { homePath } from '../router'
import { useAuth } from '../stores/auth'

const DepartmentSelect = defineAsyncComponent(() => import('./DepartmentSelect.vue'))

const auth = useAuth()
const router = useRouter()
const name = computed(() => String(auth.user?.displayName || auth.user?.username || ''))
const role = computed(() => auth.user?.roleName || roleName(auth.user?.roleCode))
const systemPath = computed(() => auth.user?.adminFlag ? '/system/users' : '/system/projects')
const accountMenu = ref<HTMLDetailsElement>()
const signingOut = ref(false)
const today = ref(new Date())
const zone = { timeZone: 'Asia/Shanghai' }
const dateText = computed(() =>
  today.value.toLocaleDateString('zh-CN', { ...zone, month: 'long', day: 'numeric' }) + ' ' +
  today.value.toLocaleDateString('zh-CN', { ...zone, weekday: 'short' }),
)
let clock: number

function closeMenu() {
  if (accountMenu.value) accountMenu.value.open = false
}

function closeOutside(event: Event) {
  if (event.target instanceof Node && !accountMenu.value?.contains(event.target)) closeMenu()
}

function escapeMenu() {
  closeMenu()
  accountMenu.value?.querySelector('summary')?.focus()
}

async function logout() {
  if (signingOut.value) return
  signingOut.value = true
  await action(() => auth.logout())
  signingOut.value = false
  if (!auth.user) await router.replace('/login')
}

// Reset the department scope before the portal can mount its workbench.
onBeforeMount(() => {
  void auth.loadDepartments()
})
onMounted(() => {
  clock = window.setInterval(() => { today.value = new Date() }, 60_000)
  document.addEventListener('click', closeOutside)
  document.addEventListener('focusin', closeOutside)
})
onUnmounted(() => {
  window.clearInterval(clock)
  document.removeEventListener('click', closeOutside)
  document.removeEventListener('focusin', closeOutside)
})
</script>

<template>
  <header class="portal-header">
    <div class="portal-shell header-inner">
      <slot>
        <router-link :to="homePath" class="portal-brand"><span class="logo" aria-hidden="true"></span>QA Diamond</router-link>
        <nav class="topnav" aria-label="全局导航">
          <router-link :to="homePath">质量门户</router-link>
          <router-link to="/pipelines/mine" :class="{ current: $route.meta.workbench === 'delivery' }">全链路智能测试</router-link>
          <router-link to="/requirements" :class="{ current: $route.meta.workbench === 'testing' }">测试管理</router-link>
        </nav>
      </slot>
      <div class="header-actions">
        <div class="department-control" :aria-busy="auth.departmentLoading">
          <el-tooltip v-if="auth.departmentError" :content="auth.departmentError">
            <button class="department-badge" type="button"
              :aria-label="auth.departmentError + ' 点击重试'" @click="auth.loadDepartments">重试加载部门</button>
          </el-tooltip>
          <DepartmentSelect v-else-if="auth.departments.length > 1 && auth.activeDepartment"
            id="activeDepartment" aria-label="切换当前部门" class="department-switch"
            :title="auth.activeDepartment.name" :model-value="auth.activeDepartment.id"
            @update:model-value="auth.selectDepartment" />
          <span v-else id="departmentBadge" class="department-badge"
            :title="auth.activeDepartment?.name || (auth.departmentLoading ? '' : '请联系系统管理员分配部门')">
            {{ auth.activeDepartment?.name || (auth.departmentLoading ? '加载中…' : '待配置部门') }}
          </span>
        </div>
        <span class="header-date">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true">
            <rect x="4" y="5" width="16" height="16" rx="2" /><path d="M4 10h16M8 3v4m8-4v4" />
          </svg>
          <time id="headerDate" :datetime="today.toLocaleDateString('sv-SE', zone)">{{ dateText }}</time>
        </span>
        <details id="accountMenu" ref="accountMenu" class="account-menu" @keydown.esc="escapeMenu">
          <summary :aria-label="name + '，账号菜单'" :title="name">
            <span id="accountAvatar" class="avatar" aria-hidden="true">{{ Array.from(name)[0] }}</span>
            <span id="accountName" class="account-name">{{ name }}</span>
            <svg width="12" height="12" viewBox="0 0 12 12" fill="none" aria-hidden="true">
              <path d="M2.5 4.5 6 8l3.5-3.5" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" />
            </svg>
          </summary>
          <div id="accountList" class="account-list">
            <div class="identity">
              <strong>{{ name }}</strong>
              <span>{{ role }}{{ auth.user?.adminFlag ? ' · 系统管理员' : '' }}</span>
            </div>
            <router-link :to="systemPath" @click="closeMenu">系统管理</router-link>
            <router-link to="/password" @click="closeMenu">修改密码</router-link>
            <button type="button" :disabled="signingOut" @click="logout">{{ signingOut ? '正在退出…' : '退出登录' }}</button>
          </div>
        </details>
      </div>
    </div>
  </header>
</template>

<style scoped>
.portal-header { color: #18263b; background: var(--portal-header-bg); border-bottom: 1px solid #d5e1f4; line-height: 1.65; }
.portal-home .portal-header { border-bottom: 0; }
.header-inner { min-height: 65px; padding-block: 0; display: flex; align-items: center; gap: 32px; }
a { text-decoration: none; color: inherit; }
button, summary { font: inherit; color: inherit; cursor: pointer; }
:is(button, summary, a):focus-visible { outline: 3px solid #48a1f1; outline-offset: 2px; }
.portal-brand { display: inline-flex; align-items: center; gap: 10px; white-space: nowrap; font-size: 21px; font-weight: 760; letter-spacing: -1px; }
.logo { width: 33px; height: 33px; background: #273b63; display: grid; place-items: center; border-radius: 9px; }
.logo::before { content: ""; width: 14px; height: 14px; border: 2px solid white; box-shadow: inset 0 0 0 3px #273b63; background: #97baff; transform: rotate(45deg); }
.topnav { display: flex; align-self: stretch; gap: 25px; }
.topnav a { display: flex; align-items: center; position: relative; white-space: nowrap; color: #57667b; font-size: 13px; font-weight: 650; }
.topnav a:is(:hover, [aria-current], .current) { color: #254aa9; }
.topnav a:is([aria-current], .current)::after { content: ""; position: absolute; bottom: 0; left: 0; right: 0; height: 3px; background: #496bd6; }
.header-actions { display: flex; align-items: center; gap: 12px; margin-left: auto; min-width: 0; }
.department-control { min-width: 0; max-width: 12rem; }
.department-badge, summary, .department-switch :deep(.el-select__wrapper) { white-space: nowrap; border: 1px solid #cbd9f0; border-radius: 999px; background: #f5f8fe; color: #304560; }
.department-badge { display: block; max-width: 100%; padding: 5px 13px; font-size: 13px; font-weight: 700; overflow: hidden; text-overflow: ellipsis; }
.department-switch { width: min(100%, 12rem); min-width: 0; }
.department-control:has(.department-switch) { width: clamp(9rem, 12vw, 12rem); }
.department-switch :deep(.el-select__wrapper) { padding-inline: 13px 10px; box-shadow: none; min-height: 33px; font-size: 13px; font-weight: 700; }
.department-switch :deep(.el-select__wrapper:is(:hover, .is-focused)) { border-color: #92addb; }
.department-switch :deep(.el-select__placeholder), .department-switch :deep(.el-select__caret) { color: #304560; }
.header-date { display: inline-flex; align-items: center; gap: 6px; color: #5c6f87; white-space: nowrap; font-size: 12px; }
.header-date svg { width: 16px; height: 16px; }
.account-menu { position: relative; flex: none; }
summary { list-style: none; display: flex; align-items: center; gap: 7px; padding: 4px 10px 4px 4px; font-size: 12px; font-weight: 650; }
summary::-webkit-details-marker { display: none; }
summary:hover, .account-menu[open] summary, button.department-badge:hover { border-color: #92addb; }
.account-menu[open] summary svg { transform: rotate(180deg); }
.avatar { display: inline-grid; place-items: center; width: 25px; height: 25px; border-radius: 50%; background: #dce8ff; color: #284eac; }
.account-name { max-width: 100px; overflow: hidden; text-overflow: ellipsis; }
.account-list { position: absolute; z-index: 100; right: 0; top: calc(100% + 8px); width: 210px; padding: 6px; border: 1px solid #dbe2e9; border-radius: 9px; background: #fff; box-shadow: 0 12px 32px #1d315122; }
.identity { display: grid; padding: 8px 10px 10px; margin-bottom: 5px; border-bottom: 1px solid #e3e8ee; font-size: 14px; overflow-wrap: anywhere; }
.identity span { color: #57667b; font-size: 12px; }
.account-list :is(a, button) { display: block; width: 100%; padding: 8px 10px; border: 0; border-radius: 5px; background: none; text-align: left; font-size: 13px; }
.account-list :is(a, button):is(:hover, [aria-current]) { background: #eef3fa; }
@media (max-width: 1120px) {
  .header-date { display: none; }
}
@media (max-width: 900px) {
  .header-inner { min-height: 56px; gap: 0 12px; flex-wrap: wrap; }
  .portal-brand { min-height: 54px; }
  .topnav { order: 3; flex: 0 0 100%; gap: 24px; }
  .topnav a { min-height: 34px; }
  .header-actions { flex: 1; justify-content: flex-end; }
}
@media (max-width: 630px) {
  .portal-brand { font-size: 18px; }
  .logo { width: 29px; height: 29px; }
  .header-actions { gap: 6px; }
  .department-control { max-width: 34vw; }
  .department-badge, .department-switch :deep(.el-select__wrapper) { padding: 4px 7px; font-size: 11px; }
  summary { padding-right: 6px; }
  .account-name { display: none; }
}
</style>
