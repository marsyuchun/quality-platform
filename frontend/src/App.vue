<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import PortalHeader from './components/PortalHeader.vue'
import NavigationIcon from './components/NavigationIcon.vue'
import { homePath, visibleMenu, workbenches } from './router'
import { useAuth } from './stores/auth'

const route = useRoute()
const auth = useAuth()
const isHome = computed(() => route.matched.some(record => record.path === homePath))
const workbench = computed(() => workbenches[String(route.meta.workbench)])
const menu = computed(() => workbench.value ? visibleMenu(workbench.value, !!auth.user?.adminFlag) : [])
// Remount department-scoped lists and dialogs before displaying data from another department.
const pageKey = computed(() => isHome.value || route.matched.some(record =>
  ['/requirements', '/requirements/follow', '/defects', '/system/projects'].includes(record.path))
  ? route.path + '/' + (auth.activeDepartment?.id || '') : route.path)
const expanded = computed(() => menu.value.filter(item => 'children' in item).map(item => item.title))
const smallScreen = window.matchMedia('(max-width: 820px)')
const mobile = ref(smallScreen.matches)
const drawerOpen = ref(false)
const folded = ref(false)
const collapsed = computed(() => !mobile.value && folded.value)
const toggleLabel = computed(() => collapsed.value ? '展开菜单' : '收起菜单')

function syncViewport() {
  mobile.value = smallScreen.matches
  drawerOpen.value = false
}
function toggleMenu() {
  if (mobile.value) drawerOpen.value = !drawerOpen.value
  else folded.value = !folded.value
}
smallScreen.addEventListener('change', syncViewport)
onUnmounted(() => smallScreen.removeEventListener('change', syncViewport))
watch(() => route.path, () => { drawerOpen.value = false })
</script>

<template>
  <el-config-provider :locale="zhCn">
    <router-view v-if="route.path === '/login' || route.path === '/password'" />
    <div v-else-if="auth.user"
      :class="{ 'portal-home': isHome, 'workbench-open': workbench, 'menu-folded': collapsed, 'drawer-open': drawerOpen }"
      @keydown.esc="drawerOpen = false">
      <PortalHeader>
        <template v-if="workbench" #default>
          <button v-if="mobile" class="menu-toggle" aria-controls="workbench-menu" :aria-expanded="drawerOpen"
            :aria-label="drawerOpen ? '收起菜单' : '展开菜单'" @click="toggleMenu">
            <NavigationIcon name="导航" />
          </button>
          <router-link class="workbench-title" :to="homePath" title="返回门户">
            <span class="workbench-mark" aria-hidden="true"></span>{{ workbench.title }}
          </router-link>
          <nav class="breadcrumb" aria-label="当前位置">
            {{ workbench.title }}
            <template v-if="route.meta.group"><span>/</span>{{ route.meta.group }}</template>
            <span>/</span><b aria-current="page">{{ route.meta.title }}</b>
          </nav>
        </template>
      </PortalHeader>
      <div :class="{ 'workbench-layout': workbench }">
        <button v-if="drawerOpen" class="drawer-shade" aria-label="关闭导航" @click="drawerOpen = false"></button>
        <aside v-if="workbench" v-show="!mobile || drawerOpen" id="workbench-menu"
          :key="String(route.meta.workbench)" class="sidebar">
          <nav :aria-label="workbench.title + '菜单'">
            <el-menu :default-active="route.path" :default-openeds="expanded" router
              :collapse="collapsed" :collapse-transition="false" @select="drawerOpen = false">
              <template v-for="item in menu" :key="item.title">
                <el-sub-menu v-if="'children' in item" :index="item.title" :aria-label="item.title">
                  <template #title><NavigationIcon :name="item.title" /><span>{{ item.title }}</span></template>
                  <el-menu-item v-for="page in item.children" :key="page.path" :index="page.path">
                    <NavigationIcon :name="page.title" />{{ page.title }}
                  </el-menu-item>
                </el-sub-menu>
                <el-menu-item v-else :index="item.path" :aria-label="item.title">
                  <NavigationIcon :name="item.title" />
                  <template #title>{{ item.title }}</template>
                </el-menu-item>
              </template>
            </el-menu>
          </nav>
          <div class="menu-footer">
            <router-link class="return-home" :to="homePath" title="返回门户" aria-label="返回门户">
              <NavigationIcon name="返回门户" /><span v-if="!collapsed">返回门户</span>
            </router-link>
            <button class="menu-toggle" :title="toggleLabel" :aria-label="toggleLabel"
              :aria-expanded="!collapsed" @click="toggleMenu"><NavigationIcon :name="toggleLabel" /></button>
          </div>
        </aside>
        <main class="main" :inert="drawerOpen">
          <router-view :key="pageKey" />
        </main>
      </div>
    </div>
    <div v-else class="password-screen"><p class="muted auth-card">正在加载…</p></div>
  </el-config-provider>
</template>
