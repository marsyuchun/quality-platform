<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeading from '../components/PageHeading.vue'
import DepartmentSelect from '../components/DepartmentSelect.vue'
import EvalDrawer from '../evaluation/EvalDrawer.vue'
import { useAuth } from '../stores/auth'
import { api, explain, query, time, type Page, type Row } from '../api/client'

const auth = useAuth()
const admin = computed(() => auth.user?.adminFlag)
const department = ref(admin.value ? '' : auth.activeDepartment?.id || '')
const rows = ref<Row[]>([]), total = ref(0), page = ref(1), q = ref(''), searchTerm = ref('')
const pageSize = 20
const removal = ref<Row | null>(null)
const loading = ref(false), error = ref('')
const editor = ref<Row | null>(null), busy = ref(false), issue = ref('')
const draft = reactive({ departmentId: '', code: '', name: '' })
let request: AbortController | undefined
const lifetime = new AbortController()

async function load(): Promise<void> {
  request?.abort()
  const current = new AbortController()
  request = current
  loading.value = true
  error.value = ''
  try {
    const scope = department.value === 'unassigned' ? { unassigned: true } : { departmentId: department.value || undefined }
    const { data } = await query<Page>('/projects', {
      page: page.value, pageSize, q: searchTerm.value, ...scope,
    }, { signal: current.signal })
    if (current.signal.aborted) return
    const last = Math.max(1, Math.ceil(data.total / pageSize))
    if (page.value > last) {
      page.value = last
      return load()
    }
    rows.value = data.items
    total.value = data.total
  } catch (cause) {
    if (!current.signal.aborted) {
      error.value = explain(cause)
      rows.value = []
      total.value = 0
    }
  } finally { if (!current.signal.aborted) loading.value = false }
}

function search() {
  searchTerm.value = q.value.trim()
  page.value = 1
  return load()
}

function edit(row?: Row) {
  if (!admin.value) return
  editor.value = row || {}
  draft.name = row?.name || ''
  draft.code = row?.code || ''
  draft.departmentId = row ? row.departmentId || '' :
    (department.value !== 'unassigned' && department.value || auth.activeDepartment?.id || '')
  issue.value = ''
}

async function save() {
  const record = editor.value
  if (!record || busy.value) return
  const body = { name: draft.name.trim(), departmentId: draft.departmentId }
  const code = draft.code.trim()
  if (!body.departmentId) { issue.value = '请选择所属部门'; return }
  if (!body.name || body.name.length > 80) { issue.value = '请输入 1 至 80 个字符的项目名称'; return }
  if (!record.id && !/^[a-zA-Z][a-zA-Z0-9_-]{0,31}$/.test(code)) { issue.value = '请检查项目编号格式'; return }
  issue.value = ''
  busy.value = true
  try {
    const config = { signal: lifetime.signal }
    if (record.id) await api.post('/projects/' + encodeURIComponent(record.id) + '/update', { ...body, revision: record.revision }, config)
    else await api.post('/projects', { ...body, code: code.toUpperCase() }, config)
    if (lifetime.signal.aborted) return
    editor.value = null
    department.value = body.departmentId
    q.value = ''
    ElMessage.success(record.id ? '项目已更新' : '已创建测试项目')
    await search()
  } catch (cause) {
    issue.value = explain(cause)
  } finally { busy.value = false }
}

async function removeProject() {
  const target = removal.value
  if (!admin.value || !target?.canDelete || busy.value) return
  busy.value = true
  try {
    await api.post('/projects/' + encodeURIComponent(target.id) + '/delete',
      { revision: target.revision }, { signal: lifetime.signal })
    if (!lifetime.signal.aborted) ElMessage.success('已删除项目「' + target.name + '」')
  } catch (cause) {
    if (!lifetime.signal.aborted) ElMessage.error(explain(cause))
  } finally {
    removal.value = null
    busy.value = false
    // A conflict or a timeout also invalidates our local deletion eligibility.
    if (!lifetime.signal.aborted) await load()
  }
}

onMounted(load)
onUnmounted(() => { request?.abort(); lifetime.abort() })
</script>

<template>
  <PageHeading title="项目管理" section="系统管理" :description="admin ? '按部门创建和维护测试项目。仅可删除没有需求的项目。' : '查看当前部门的测试项目'">
    <el-button v-if="admin" type="primary" @click="edit()">新增项目</el-button>
  </PageHeading>
  <section class="table-panel">
    <div class="filter-bar">
      <el-select v-if="admin" v-model="department" aria-label="筛选部门" style="width: 200px" filterable @change="search">
        <el-option label="全部部门" value="" />
        <el-option v-for="d in auth.departments" :key="d.id" :label="d.name" :value="d.id" />
        <el-option label="未归属" value="unassigned" />
      </el-select>
      <el-input v-model="q" aria-label="项目名称或编号" placeholder="搜索项目名称或编号" clearable @keyup.enter="search" @clear="search" />
      <el-button type="primary" @click="search">查询</el-button><el-button @click="load">刷新</el-button>
    </div>
    <p v-if="error" role="alert">项目查询失败，{{ error }}</p>
    <el-table v-else :data="rows" v-loading="loading" row-key="id" empty-text="当前范围暂无项目">
      <el-table-column label="项目名称" prop="name" min-width="180" show-overflow-tooltip />
      <el-table-column label="项目编号" prop="projectNumber" min-width="125" show-overflow-tooltip />
      <el-table-column label="所属部门" min-width="155"><template #default="{ row }">{{ row.departmentName || '未归属' }}</template></el-table-column>
      <el-table-column label="来源" width="115"><template #default="{ row }">{{ row.origin === 'manual' ? '手工创建' : '云效历史' }}</template></el-table-column>
      <el-table-column label="更新时间" min-width="180"><template #default="{ row }">{{ time(row.updatedAt) }}</template></el-table-column>
      <el-table-column v-if="admin" label="需求校验" width="168">
        <template #default="{ row }">
          <el-tag v-if="row.canDelete === true" type="success" size="small">无需求</el-tag>
          <el-tag v-else type="warning" size="small">有需求，禁止删除</el-tag>
        </template>
      </el-table-column>
      <el-table-column v-if="admin" label="操作" width="122" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" :disabled="loading || busy" @click="edit(row)">编辑</el-button>
          <el-button link type="danger" :disabled="row.canDelete !== true || loading || busy"
            :title="row.canDelete ? '删除项目' : '该项目下存在需求，无法删除'" @click="removal = row">删除</el-button>
        </template>
      </el-table-column>
    </el-table>
    <div v-if="total" class="pagination"><el-pagination v-model:current-page="page" :total="total" :page-size="pageSize" layout="total, prev, pager, next" @current-change="load" /></div>
  </section>
  <el-dialog v-if="removal && admin" :model-value="true" title="确认删除项目？" width="480px" align-center
    class="project-removal" modal-class="ev-transparent" append-to-body :close-on-click-modal="false"
    :show-close="!busy" :close-on-press-escape="!busy" @close="removal = null">
    <dl class="project-summary">
      <dt>项目名称</dt><dd>{{ removal.name }}</dd>
      <dt>项目编号</dt><dd>{{ removal.projectNumber }}</dd>
      <dt>所属部门</dt><dd>{{ removal.departmentName || '未归属' }}</dd>
      <dt>关联需求</dt><dd>无</dd>
    </dl>
    <p class="removal-notice">项目将从管理目录、项目选项和飞书写入范围移除。已有任务、缺陷和历史记录保留，原编号及同部门名称仍由该项目占用。</p>
    <template #footer>
      <el-button :disabled="busy" @click="removal = null">取消</el-button>
      <el-button type="danger" :loading="busy" @click="removeProject">确认删除</el-button>
    </template>
  </el-dialog>
  <EvalDrawer v-if="editor" :title="editor.id ? '编辑项目' : '新增项目'" :busy="busy" @close="editor = null">
    <el-form label-position="top" :disabled="busy" @submit.prevent="save">
      <el-form-item label="所属部门" required>
        <DepartmentSelect v-model="draft.departmentId" aria-label="所属部门" placeholder="选择项目归属部门" />
      </el-form-item>
      <el-form-item label="项目名称" required><el-input v-model="draft.name" maxlength="80" placeholder="同一部门内唯一" /></el-form-item>
      <el-form-item label="项目编号" required>
        <el-input v-model="draft.code" :readonly="!!editor.id" :maxlength="editor.id ? 128 : 32" placeholder="例如 CRM_SALES" />
        <p class="field-help">{{ editor.id ? '项目编号创建后不可修改。' : '英文字母开头，可含数字、下划线和短横线，最多 32 位。统一转为大写，全局唯一。' }}</p>
      </el-form-item>
    </el-form>
    <p v-if="editor.id && (editor.departmentId || '') !== draft.departmentId" class="ev-help">
      所属部门将由「{{ editor.departmentName || '未归属' }}」调整为「{{ auth.departments.find(d => d.id === draft.departmentId)?.name }}」，已有需求、任务和缺陷的归属保持不变。
    </p>
    <p v-if="issue" class="ev-error" role="alert">{{ issue }}</p>
    <template #footer>
      <el-button :disabled="busy" @click="editor = null">取消</el-button>
      <el-button type="primary" :loading="busy" @click="save">保存</el-button>
    </template>
  </EvalDrawer>
</template>

<style scoped>
:global(.project-removal.el-dialog) {
  border: 1px solid #c7d5ef;
  border-top: 4px solid #315ad8;
  box-shadow: 0 16px 72px #263d7044, 0 5px 16px #263d702b;
}
.project-summary { display: grid; grid-template-columns: 82px 1fr; gap: 10px; margin: 10px 0 18px }
.project-summary dt { color: #657998 }
.project-summary dd { margin: 0; color: #1d304a; font-weight: 550; overflow-wrap: anywhere }
.removal-notice { background: #fff6ec; border: 1px solid #ffdfbc; border-radius: 8px; padding: 12px; color: #764216; line-height: 1.7; margin: 0 }
</style>
