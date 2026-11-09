<script setup lang="ts">
import { useRoute, useRouter } from 'vue-router'
import { computed } from 'vue'
import { ElConfigProvider, ElMenu, ElMenuItem, ElSubMenu } from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import 'element-plus/es/components/menu/style/css'
import 'element-plus/es/components/menu-item/style/css'
import 'element-plus/es/components/sub-menu/style/css'
import { navigation } from './router'
import { useAuth } from './stores/auth'
import { action, roleName } from './api/client'

const route = useRoute(), router = useRouter(), auth = useAuth()
const menus = computed(() => navigation
  .map(group => ({ ...group, children: group.children?.filter(item => auth.user?.adminFlag || !item.adminOnly) }))
  .filter(group => (auth.user?.adminFlag || !group.adminOnly) && (!group.children || group.children.length > 0)))
async function logout() { await action(async () => { await auth.logout(); await router.replace('/login') }) }
</script>

<template>
  <el-config-provider :locale="zhCn">
  <router-view v-if="route.path === '/login' || route.path === '/password'" />
  <div v-else-if="auth.user" class="workspace">
    <aside class="sidebar">
      <div class="brand"><span class="brand-mark">◇</span> QA Diamond</div>
      <p class="brand-caption">研发协作平台</p>
      <nav aria-label="平台主导航">
        <el-menu :default-active="route.path" :default-openeds="['定时任务', '连接器管理', '系统管理']" router>
          <template v-for="group in menus" :key="group.title">
            <el-sub-menu v-if="group.children" :index="group.title">
              <template #title>{{ group.title }}</template>
              <el-menu-item v-for="item in group.children" :key="item.path" :index="item.path">
                {{ item.title }}
              </el-menu-item>
            </el-sub-menu>
            <el-menu-item v-else :index="group.path!">{{ group.title }}</el-menu-item>
          </template>
        </el-menu>
      </nav>
      <div class="sidebar-footer"><div class="account-avatar">{{ auth.user.displayName?.slice(0,1) }}</div><strong>{{ auth.user.displayName }}</strong><span>{{ roleName(auth.user.roleCode) }}{{ auth.user.adminFlag ? ' · 系统管理员' : '' }}</span><div class="account-actions"><button @click="router.push('/password')">修改密码</button><button @click="logout">退出登录</button></div></div>
    </aside>
    <main class="main"><router-view /></main>
  </div>
  <div v-else class="password-screen"><p class="muted auth-card">正在加载…</p></div>
  </el-config-provider>
</template>
