<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { isAxiosError } from 'axios'
import PageHeading from '../components/PageHeading.vue'
import EvalDrawer from '../evaluation/EvalDrawer.vue'
import { api, query, explain } from '../api/client'
import { useAuth } from '../stores/auth'
import { ElMessage } from '../ui'
import { roleValidation, type Role } from '../roles'

const auth = useAuth()
const roles = ref<Role[]>([]), current = ref<Role>()
const loading = ref(false), open = ref(false), saving = ref(false)
const error = ref(''), saveError = ref('')
const invalid = reactive({ name: '', code: '' })
const form = reactive({ code: '', name: '' })
const own = computed(() => !!current.value && current.value.code === auth.user?.roleCode)

async function load() {
  if (loading.value) return
  loading.value = true
  error.value = ''
  try {
    roles.value = (await query<Role[]>('/roles')).data
  } catch (cause) {
    error.value = explain(cause)
  } finally {
    loading.value = false
  }
}

function edit(role?: Role) {
  current.value = role
  form.code = role?.code || ''
  form.name = role?.name || ''
  invalid.name = invalid.code = saveError.value = ''
  open.value = true
}

async function save() {
  if (saving.value) return
  saveError.value = ''
  const role = current.value
  Object.assign(invalid, roleValidation(form.name, form.code, roles.value, role))
  if (invalid.name || invalid.code) return
  saving.value = true
  try {
    const changes = { name: form.name.trim() }
    const { data } = role
      ? await api.put('/roles/' + encodeURIComponent(role.code), { ...changes, revision: role.revision })
      : await api.post('/roles', { ...changes, code: form.code.trim().toUpperCase() })
    open.value = false
    if (auth.user && own.value) auth.user.roleName = data.name
    ElMessage.success(role ? '角色已保存' : '角色已新增')
    await load()
  } catch (cause) {
    const code = isAxiosError(cause) && cause.response?.data?.code
    if (code === 'ROLE_CODE_EXISTS') invalid.code = '角色标识已存在，请更换'
    else if (code === 'ROLE_NAME_EXISTS') invalid.name = '角色名称已存在，请更换'
    else saveError.value = explain(cause)
  } finally {
    saving.value = false
  }
}

onMounted(load)
</script>

<template>
  <PageHeading title="角色管理" section="系统管理" description="业务角色用于标识岗位。所属部门和系统管理员身份在用户管理中设置。">
    <el-button :loading="loading" @click="load">刷新</el-button>
    <el-button v-if="auth.user?.adminFlag" type="primary" :disabled="loading || !!error" @click="edit()">新增角色</el-button>
  </PageHeading>
  <section class="table-panel" aria-labelledby="roles-title">
    <div class="panel-title">
      <h2 id="roles-title">业务角色</h2>
      <span v-if="!error" class="muted">共 {{ roles.length }} 个角色</span>
    </div>
    <el-alert v-if="error" :title="error" type="error" :closable="false" />
    <el-table v-else v-loading="loading" :data="roles" row-key="code" empty-text="暂无角色">
      <el-table-column label="角色名称" prop="name" min-width="130" />
      <el-table-column label="角色标识" prop="code" min-width="152" show-overflow-tooltip />
      <el-table-column label="类型" width="110">
        <template #default="{ row }"><el-tag :type="row.builtIn ? 'info' : 'success'">{{ row.builtIn ? '内置' : '自定义' }}</el-tag></template>
      </el-table-column>
      <template v-if="auth.user?.adminFlag">
        <el-table-column label="使用人数" prop="userCount" width="94" />
        <el-table-column label="操作" width="98">
          <template #default="{ row }"><el-button link type="primary" @click="edit(row)">编辑</el-button></template>
        </el-table-column>
      </template>
      <el-table-column v-else label="说明" prop="description" min-width="230" />
    </el-table>
  </section>

  <EvalDrawer v-if="open && auth.user?.adminFlag" :title="current ? '编辑角色' : '新增角色'" :busy="saving" @close="open = false">
    <form id="role-form" class="role-form" novalidate @submit.prevent="save">
      <div class="ev-grid">
        <label>角色名称
          <input v-model="form.name" aria-label="角色名称" :aria-invalid="!!invalid.name" required placeholder="如 测试负责人" maxlength="40" @input="invalid.name = ''" />
          <small v-if="invalid.name" role="alert">{{ invalid.name }}</small>
        </label>
        <label>角色标识
          <input v-model="form.code" aria-label="角色标识" :aria-invalid="!!invalid.code" required :readonly="!!current" placeholder="如 QA_LEAD" @input="invalid.code = ''" />
          <small v-if="invalid.code" role="alert">{{ invalid.code }}</small>
        </label>
      </div>
      <small>{{ current ? '角色标识创建后不可修改。' : '标识以英文字母开头，允许字母、数字和下划线，1–16 位。保存时转为大写，全局唯一。' }}</small>
      <p v-if="current" class="ev-help">当前有 {{ current.userCount }} 位用户使用此角色。更名不改变所属部门和系统管理员身份。</p>
      <p v-if="saveError" class="ev-error" role="alert">{{ saveError }}</p>
    </form>
    <template #footer>
      <button class="ev-button" :disabled="saving" @click="open = false">取消</button>
      <button class="ev-primary" type="submit" form="role-form" :disabled="saving">{{ saving ? '保存中…' : current ? '保存修改' : '保存角色' }}</button>
    </template>
  </EvalDrawer>
</template>

<style scoped>
.role-form { display: grid; gap: 14px }
.role-form small[role=alert] { color: #b22c3e }
.role-form input[aria-invalid=true] { border-color: #d05f65 }
.role-form input[readonly] { background: #f5f7fa; color: #6a7690 }
</style>
