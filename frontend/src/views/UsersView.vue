<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessageBox } from 'element-plus'
import PageHeading from '../components/PageHeading.vue'
import DepartmentSelect from '../components/DepartmentSelect.vue'
import { api, action, explain, roleName, type Page, type Row } from '../api/client'
import { useAuth } from '../stores/auth'

const auth = useAuth()
const router = useRouter()
const rows = ref<Row[]>([])
const page = ref(1)
const total = ref(0)
const q = ref('')
const loading = ref(false)
const error = ref('')
const projects = ref<Row[]>([])
const roles = ref<{ code: string; name: string }[]>([])
const optionsLoading = ref(false)
const optionsError = ref('')
const busy = ref(false)
const dialog = ref(false)
const editing = ref<Row | null>(null)
const credential = ref('')
const form = reactive({
  username: '', displayName: '', roleCode: 'DEV', adminFlag: false,
  departmentIds: [] as string[], projectIds: [] as string[],
})
const departmentNames = computed(() => new Map(auth.departments.map(item => [item.id, item.name])))
let listRequest: AbortController | undefined
let optionsRequest: AbortController | undefined

function departmentSummary(row: Row) {
  if (row.adminFlag) return '全部部门'
  const ids: string[] = row.departmentIds ?? []
  if (!ids.length) return '待配置部门'
  const names = ids.map(id => departmentNames.value.get(id))
  return names.every(Boolean) ? names.join('、') : ids.length + ' 个部门'
}

async function load() {
  listRequest?.abort()
  const request = new AbortController()
  listRequest = request
  loading.value = true
  error.value = ''
  try {
    const { data } = await api.get<Page>('/users', {
      params: { q: q.value.trim(), page: page.value }, signal: request.signal,
    })
    if (request.signal.aborted) return
    rows.value = data.items
    total.value = data.total
  } catch (cause) {
    if (!request.signal.aborted) error.value = explain(cause)
  } finally {
    if (!request.signal.aborted) loading.value = false
  }
}

function search() {
  page.value = 1
  return load()
}

async function loadProjects(signal: AbortSignal) {
  const all: Row[] = []
  let currentPage = 1
  while (true) {
    const { data } = await api.get<Page>('/projects/options', {
      params: { scope: 'directory', page: currentPage++, pageSize: 200 }, signal,
    })
    all.push(...data.items)
    if (all.length >= data.total || !data.items.length) return all
  }
}

async function loadOptions() {
  optionsRequest?.abort()
  const request = new AbortController()
  optionsRequest = request
  optionsLoading.value = true
  optionsError.value = ''
  try {
    const [roleList, projectList] = await Promise.all([
      api.get('/roles', { signal: request.signal }),
      loadProjects(request.signal),
      auth.loadDepartments(),
    ])
    if (request.signal.aborted) return
    if (auth.departmentError) {
      optionsError.value = auth.departmentError
      return
    }
    roles.value = roleList.data
    projects.value = projectList
  } catch (cause) {
    if (!request.signal.aborted) optionsError.value = explain(cause)
  } finally {
    if (!request.signal.aborted) optionsLoading.value = false
  }
}

function open(row: Row | null = null) {
  editing.value = row
  Object.assign(form, {
    username: row?.username || '', displayName: row?.displayName || '',
    roleCode: row?.roleCode || 'DEV', adminFlag: row?.adminFlag || false,
    departmentIds: [...(row?.departmentIds ?? [])], projectIds: [...(row?.projectIds ?? [])],
  })
  dialog.value = true
  void loadOptions()
}

async function save() {
  if (busy.value || optionsLoading.value || optionsError.value) return
  if (!editing.value && (!/^[A-Za-z][A-Za-z0-9_.-]{2,31}$/.test(form.username) || !form.displayName.trim())) {
    await ElMessageBox.alert('账号需以字母开头，长度为 3–32 位。请同时填写姓名。', '请检查输入')
    return
  }
  busy.value = true
  const user = editing.value
  const self = user && user.id === auth.user?.id
  await action(async () => {
    if (user) {
      const { roleCode, adminFlag, departmentIds, projectIds } = form
      await api.put('/users/' + user.id + '/permissions', { roleCode, adminFlag, departmentIds, projectIds })
    } else {
      credential.value = (await api.post('/users', form)).data.temporaryPassword
    }
    dialog.value = false
    if (self) {
      auth.clear()
      await router.replace('/login')
    } else {
      await load()
    }
  }, self ? '权限已更新，请重新登录' : user ? '角色与权限已保存' : '用户已创建')
  busy.value = false
}

async function toggle(row: Row) {
  try {
    await ElMessageBox.confirm(
      row.enabled ? `禁用「${row.displayName}」并终止该账号的登录会话？` : `确认重新启用「${row.displayName}」？`,
      row.enabled ? '禁用用户' : '启用用户',
      { type: 'warning', confirmButtonText: '确定', cancelButtonText: '取消' },
    )
  } catch { return }
  await action(async () => {
    await api.put('/users/' + row.id + '/enabled', { enabled: !row.enabled })
    await load()
  }, '账号状态已更新')
}

async function reset(row: Row) {
  try {
    await ElMessageBox.confirm(`为「${row.displayName}」生成新的临时密码？原会话将失效。`, '重置密码', {
      type: 'warning', confirmButtonText: '重置密码', cancelButtonText: '取消',
    })
  } catch { return }
  await action(async () => {
    credential.value = (await api.post('/users/' + row.id + '/reset-password')).data.temporaryPassword
  })
}

onMounted(load)
onUnmounted(() => {
  listRequest?.abort()
  optionsRequest?.abort()
})
</script>

<template>
  <PageHeading title="用户管理" section="系统管理" description="管理平台账号、业务角色、所属部门和项目权限。">
    <el-button type="primary" @click="open()">新增用户</el-button>
  </PageHeading>
  <section class="table-panel" aria-labelledby="users-title">
    <div class="panel-title">
      <h2 id="users-title">用户列表</h2>
      <span v-if="!error" class="muted">{{ total }} 位成员</span>
    </div>
    <div class="filter-bar">
      <el-input v-model="q" aria-label="搜索姓名或账号" placeholder="搜索姓名或账号" clearable @keyup.enter="search" @clear="search" />
      <el-button @click="search">查询</el-button>
    </div>
    <el-alert v-if="error" type="error" :title="error" :closable="false" />
    <el-table v-else :data="rows" v-loading="loading" row-key="id" empty-text="没有符合条件的用户">
      <el-table-column label="用户 / 账号" min-width="190">
        <template #default="{ row }">
          <strong>{{ row.displayName }}</strong><span class="cell-dot">·</span>{{ row.username }}
          <div class="cell-caption">{{ row.adminFlag ? '全部项目' : row.projectIds.length + ' 个授权项目' }}</div>
        </template>
      </el-table-column>
      <el-table-column label="业务角色" min-width="135">
        <template #default="{ row }">
          {{ row.roleName || roleName(row.roleCode) }}
          <div v-if="row.adminFlag" class="cell-caption">系统管理员</div>
        </template>
      </el-table-column>
      <el-table-column label="所属部门" min-width="160" show-overflow-tooltip>
        <template #default="{ row }">{{ departmentSummary(row) }}</template>
      </el-table-column>
      <el-table-column label="状态" width="130">
        <template #default="{ row }">
          <el-tag :type="row.enabled ? 'success' : 'info'">{{ row.enabled ? '启用' : '禁用' }}</el-tag>
          <div v-if="row.mustChangePassword" class="cell-caption">待修改初始密码</div>
        </template>
      </el-table-column>
      <el-table-column label="操作" min-width="255">
        <template #default="{ row }">
          <el-button link type="primary" @click="open(row)">设置角色与权限</el-button>
          <el-button link :type="row.enabled ? 'danger' : 'primary'" :disabled="row.id === auth.user?.id"
            @click="toggle(row)">{{ row.enabled ? '禁用' : '启用' }}</el-button>
          <el-button link type="primary" :disabled="row.id === auth.user?.id" @click="reset(row)">重置密码</el-button>
        </template>
      </el-table-column>
    </el-table>
    <div v-if="!error" class="pagination">
      <el-pagination v-model:current-page="page" :total="total" :page-size="20" layout="total, prev, pager, next" @current-change="load" />
    </div>
  </section>
  <p class="page-footnote">当前账号不可自我禁用。至少保留一位启用的系统管理员。</p>

  <el-dialog v-model="dialog" :title="editing ? '设置角色与权限' : '新增用户'" width="min(92vw, 35rem)" destroy-on-close
    :close-on-click-modal="false" :close-on-press-escape="!busy" :show-close="!busy" @close="optionsRequest?.abort()">
    <div v-if="optionsError" role="alert">
      {{ optionsError }} <el-button link type="primary" @click="loadOptions">重试</el-button>
    </div>
    <p v-else-if="optionsLoading" class="muted" role="status">正在加载角色、部门和项目…</p>
    <el-form v-else label-position="top" :disabled="busy" @submit.prevent="save">
      <div v-if="editing" class="form-intro">{{ editing.displayName }} · {{ editing.username }}</div>
      <template v-else>
        <el-form-item label="账号" required>
          <el-input v-model="form.username" placeholder="字母开头，3–32 位" maxlength="32" />
        </el-form-item>
        <el-form-item label="姓名" required><el-input v-model="form.displayName" maxlength="80" /></el-form-item>
      </template>
      <el-form-item label="业务角色" required>
        <el-select v-model="form.roleCode" aria-label="业务角色" filterable>
          <el-option v-for="role in roles" :key="role.code" :label="role.name" :value="role.code" />
        </el-select>
      </el-form-item>
      <el-form-item label="系统管理权限">
        <el-checkbox v-model="form.adminFlag">设为系统管理员</el-checkbox>
        <p v-if="form.adminFlag" class="field-help">可管理用户、部门、角色和飞书连接器，并访问全部部门和项目。</p>
      </el-form-item>
      <template v-if="!form.adminFlag">
        <el-form-item label="所属部门">
          <DepartmentSelect v-model="form.departmentIds" aria-label="所属部门"
            :disabled="!auth.departments.length" :placeholder="auth.departments.length ? '选择一个或多个部门' : '暂无部门'" />
          <p class="field-help">{{ auth.departments.length ? '仅授权勾选的部门。分配多个部门后，用户可在顶部切换。' : '可先保存用户，待部门管理中新增部门后再分配。' }}</p>
        </el-form-item>
        <el-form-item label="授权项目">
          <el-select v-model="form.projectIds" aria-label="授权项目" multiple filterable placeholder="选择可访问的项目">
            <el-option v-for="project in projects" :key="project.id" :label="project.name" :value="project.id" />
          </el-select>
        </el-form-item>
      </template>
      <p v-if="editing?.id === auth.user?.id" class="field-help">保存当前账号的权限后需重新登录。</p>
    </el-form>
    <template #footer>
      <el-button :disabled="busy" @click="dialog = false">取消</el-button>
      <el-button type="primary" :disabled="optionsLoading || !!optionsError" :loading="busy" @click="save">保存</el-button>
    </template>
  </el-dialog>
  <el-dialog :model-value="!!credential" title="请保存临时密码" width="520px" :close-on-click-modal="false" @close="credential = ''">
    <el-alert title="密码只显示本次，有效期 24 小时。用户首次登录需要修改密码。" type="warning" :closable="false" />
    <div class="credential">{{ credential }}</div>
    <p class="muted">请通过安全的渠道交付给用户。关闭后无法再次查看原文。</p>
    <template #footer><el-button type="primary" @click="credential = ''">已保存，关闭</el-button></template>
  </el-dialog>
</template>
