<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import type { BusinessLine, Catalog } from '../automation/model'
import { useAutomation } from '../automation/useAutomation'
import AutomationBusinessLineForm from '../components/AutomationBusinessLineForm.vue'
import PageHeading from '../components/PageHeading.vue'
import SystemNameEditor from '../components/SystemNameEditor.vue'
import { useAuth, type Department } from '../stores/auth'

const auth = useAuth()
const editing = ref<Department | null>(null)
const headquarters = computed(() => auth.departments.find(item => item.parentId === null))
const managing = ref<Department>()
const editingLine = ref<BusinessLine | null>()
const savingLine = ref(false)
const { data: catalog, loading, load, error } = useAutomation<Catalog>('catalog',
  { businessLines: [], environments: [] }, () => ({ departmentId: managing.value?.id }))

function manageLines(department: Department) {
  managing.value = department
  editingLine.value = undefined
  void load()
}

function lineSaved() {
  editingLine.value = undefined
  void load()
}

function addDepartment(parent = headquarters.value) {
  editing.value = { id: '', name: '', parentId: parent?.id ?? null }
}

function levelName(depth: number) {
  return ['总部', '一级部门', '二级部门', '三级部门', '四级部门', '五级部门'][depth] || `第 ${depth} 级部门`
}

async function saved() {
  editing.value = null
  await auth.loadDepartments()
}

onMounted(() => {
  if (!auth.departmentLoading) void auth.loadDepartments()
})
</script>

<template>
  <PageHeading title="部门管理" section="系统管理" description="从总部逐级维护部门，系统管理员可访问全部部门。">
    <el-button :loading="auth.departmentLoading" @click="auth.loadDepartments">刷新</el-button>
    <el-button type="primary" :disabled="auth.departmentLoading || !!auth.departmentError" @click="addDepartment()">新增部门</el-button>
  </PageHeading>
  <section class="table-panel" aria-labelledby="departments-title">
    <div class="panel-title">
      <h2 id="departments-title">部门列表</h2>
      <span v-if="!auth.departmentError" class="muted">共 {{ auth.departments.length }} 个部门</span>
    </div>
    <el-alert v-if="auth.departmentError" :title="auth.departmentError" type="error" :closable="false">
      <el-button type="primary" link @click="auth.loadDepartments">重试</el-button>
    </el-alert>
    <el-table v-else v-loading="auth.departmentLoading" :data="auth.departmentTree" row-key="id"
      default-expand-all :indent="22" empty-text="暂无部门">
      <el-table-column label="部门名称" prop="name" min-width="210" show-overflow-tooltip />
      <el-table-column label="组织层级" min-width="110">
        <template #default="{ row }">
          <el-tag :type="row.depth === 0 ? 'primary' : 'info'">{{ levelName(row.depth) }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="操作" min-width="228">
        <template #default="{ row }">
          <el-button link type="primary" @click="addDepartment(row)">新增下级</el-button>
          <el-button link type="primary" @click="editing = row">编辑</el-button>
          <el-button link type="primary" @click="manageLines(row)">业务线</el-button>
        </template>
      </el-table-column>
    </el-table>
  </section>
  <SystemNameEditor v-if="editing" resource="departments" :id="editing.id" :name="editing.name" :parent-id="editing.parentId"
    @close="editing = null" @saved="saved" />
  <el-dialog v-if="managing" :model-value="true" title="业务线管理" width="560px"
    :show-close="!savingLine" :close-on-click-modal="false" :close-on-press-escape="!savingLine" @close="managing = undefined">
    <div class="line-row">
      <h2>{{ managing.name }}</h2>
      <el-button type="primary" :disabled="loading || !!error || editingLine !== undefined" @click="editingLine = null">
        新增业务线
      </el-button>
    </div>
    <p class="field-help">本部门成员共享业务线下的场景和环境。业务线改名不会改变部门授权。</p>
    <el-alert v-if="error" :title="error" type="warning" :closable="false">
      <el-button type="primary" link @click="load">重试</el-button>
    </el-alert>
    <div v-else v-loading="loading" class="line-list">
      <template v-if="!loading">
        <AutomationBusinessLineForm v-if="editingLine !== undefined" v-model:saving="savingLine" cancellable
          :department-id="managing.id" :current="editingLine ?? undefined" @saved="lineSaved" @cancel="editingLine = undefined" />
        <p v-else-if="!catalog.businessLines.length" class="empty-caption">该部门尚未添加业务线。</p>
        <div v-for="line in catalog.businessLines" :key="line.id" class="line-row">
          <span>{{ line.name }}</span>
          <el-button type="primary" link :disabled="editingLine !== undefined" @click="editingLine = line">重命名</el-button>
        </div>
      </template>
    </div>
    <template #footer><el-button :disabled="savingLine" @click="managing = undefined">关闭</el-button></template>
  </el-dialog>
</template>

<style scoped>
.line-list { min-height: 64px; margin-top: 16px; }
.line-row { display: flex; align-items: center; justify-content: space-between; gap: 12px; overflow-wrap: anywhere; }
.line-list .line-row { padding: 14px 0; border-bottom: 1px solid #e6edf3; }
</style>
