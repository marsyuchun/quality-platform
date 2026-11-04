import { defineStore } from 'pinia'
import { ref } from 'vue'
import { api, refreshCsrf, clearCsrf, type Row } from '../api/client'

export const useAuth = defineStore('auth', () => {
  const user = ref<Row | null>(null)
  const initialized = ref(false)
  async function load() { try { user.value = (await api.get('/auth/me')).data } catch { user.value = null } initialized.value = true }
  async function login(username: string, password: string) { user.value = (await api.post('/auth/login', { username, password })).data; initialized.value = true; await refreshCsrf() }
  async function logout() { await api.post('/auth/logout'); user.value = null; await refreshCsrf() }
  function clear() { user.value = null; initialized.value = true; clearCsrf() }
  return { user, initialized, load, login, logout, clear }
})
