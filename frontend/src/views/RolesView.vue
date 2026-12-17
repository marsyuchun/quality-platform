<script setup lang="ts">
import { onMounted, ref } from 'vue'
import PageHeading from '../components/PageHeading.vue'
import SystemNameEditor from '../components/SystemNameEditor.vue'
import { api, explain } from '../api/client'
import { useAuth } from '../stores/auth'

type Role = { code: string; name: string; description: string; builtIn: boolean }

const auth = useAuth()
const roles = ref<Role[]>([])
const editing = ref<Pick<Role, 'code' | 'name'> | null>(null)
const loading = ref(false)
const error = ref('')

async function load() {
  loading.value = true
  error.value = ''
  try {
    roles.value = (await api.get<Role[]>('/roles')).data
  } catch (cause) {
    error.value = explain(cause)
  } finally {
    loading.value = false
  }
}

async function saved(name: string) {
  if (auth.user && auth.user.roleCode === editing.value?.code) auth.user.roleName = name
  editing.value = null
  await load()
}

onMounted(load)
</script>

<template>
  <PageHeading title="角色管理" section="系统管理" description="业务角色用于区分团队职责。部门、项目和系统管理权限在用户管理中单独分配。">
    <el-button :loading="loading" @click="load">刷新</el-button>
    <el-button v-if="auth.user?.adminFlag" type="primary" @click="editing = { code: '', name: '' }">新增角色</el-button>
  </PageHeading>
  <section class="table-panel" aria-labelledby="roles-title">
    <div class="panel-title">
      <h2 id="roles-title">业务角色</h2>
      <span v-if="!error" class="muted">共 {{ roles.length }} 个角色</span>
    </div>
    <el-alert v-if="error" :title="error" type="error" :closable="false" />
    <el-table v-else v-loading="loading" :data="roles" row-key="code" empty-text="暂无角色">
      <el-table-column label="角色名称" prop="name" min-width="140" />
      <el-table-column label="角色标识" prop="code" min-width="150" show-overflow-tooltip />
      <el-table-column label="能力说明" prop="description" min-width="230" />
      <el-table-column v-if="auth.user?.adminFlag" label="操作" width="128">
        <template #default="{ row }">
          <span v-if="row.builtIn" class="muted">内置角色</span>
          <el-button v-else link type="primary" @click="editing = row">编辑</el-button>
        </template>
      </el-table-column>
    </el-table>
  </section>
  <SystemNameEditor v-if="editing && auth.user?.adminFlag" resource="roles" :id="editing.code" :name="editing.name"
    @close="editing = null" @saved="saved" />
</template>
