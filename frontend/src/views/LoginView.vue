<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { homePath } from '../router'
import { useAuth } from '../stores/auth'
import { explain } from '../api/client'
const auth = useAuth(), router = useRouter()
const username = ref(''), password = ref(''), busy = ref(false), error = ref('')
async function submit() {
  if (!username.value || !password.value || busy.value) return
  busy.value = true; error.value = ''
  try { await auth.login(username.value, password.value); password.value = ''; await router.replace(auth.user?.mustChangePassword ? '/password' : homePath) }
  catch (e) { error.value = explain(e) } finally { busy.value = false }
}
</script>
<template>
  <div class="auth-screen"><div class="auth-intro"><span class="auth-logo">◇ QA Diamond</span><h1>让协作有序，<br>让交付可见。</h1><p>查看项目需求、关联任务与缺陷。</p><div class="auth-intro-foot">研发 · 测试 · 产品</div></div>
    <section class="auth-card"><p class="eyebrow">欢迎回来</p><h1>登录质量门户</h1><p class="muted">使用管理员为你分配的账号登录</p>
      <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon />
      <el-form label-position="top" @submit.prevent="submit"><el-form-item label="账号"><el-input v-model="username" autocomplete="username" placeholder="请输入账号" size="large" maxlength="32" /></el-form-item><el-form-item label="密码"><el-input v-model="password" type="password" show-password autocomplete="current-password" placeholder="请输入密码" size="large" maxlength="128" /></el-form-item><el-button type="primary" size="large" native-type="submit" :loading="busy" class="full-width">登录</el-button></el-form>
      <p class="help-text">首次登录需要修改初始密码。<br>如果忘记密码，请联系系统管理员重置。</p>
    </section>
  </div>
</template>
