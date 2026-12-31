<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { useAuth } from '../stores/auth'
import { api, explain } from '../api/client'
const auth = useAuth(), router = useRouter()
const oldPassword = ref(''), newPassword = ref(''), confirm = ref(''), busy = ref(false), error = ref('')
async function submit() {
  error.value = ''
  if (!/^(?=.*[A-Za-z])(?=.*\d).{12,72}$/.test(newPassword.value)) { error.value = '新密码需为 12–72 位，并包含字母和数字'; return }
  if (confirm.value !== newPassword.value) { error.value = '两次输入的新密码不一致'; return }
  busy.value = true
  try { await api.post('/auth/password', { oldPassword: oldPassword.value, newPassword: newPassword.value }); auth.clear(); await router.replace('/login') }
  catch (e) { error.value = explain(e) } finally { busy.value = false }
}
</script>
<template><div class="password-screen"><section class="auth-card"><span class="eyebrow">◇ QA Diamond</span><h1>{{ auth.user?.mustChangePassword ? '设置你的新密码' : '修改登录密码' }}</h1><p class="muted">密码修改成功后，所有已登录会话将失效。</p><el-alert v-if="error" :title="error" type="error" :closable="false" />
  <el-form label-position="top" @submit.prevent="submit"><el-form-item label="当前密码"><el-input v-model="oldPassword" type="password" autocomplete="current-password" show-password /></el-form-item><el-form-item label="新密码"><el-input v-model="newPassword" type="password" autocomplete="new-password" placeholder="12–72 位，包含字母和数字" show-password /></el-form-item><el-form-item label="确认新密码"><el-input v-model="confirm" type="password" autocomplete="new-password" show-password /></el-form-item><el-button type="primary" native-type="submit" :loading="busy" class="full-width">保存密码并重新登录</el-button><el-button v-if="!auth.user?.mustChangePassword" class="full-width secondary-back" @click="router.back()">返回</el-button></el-form>
</section></div></template>
