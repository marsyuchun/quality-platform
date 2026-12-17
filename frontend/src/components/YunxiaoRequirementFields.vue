<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { api, explain } from '../api/client'
import { requirementFieldType, type RequirementField } from '../api/requirementFields'
import ExecutionDetails from './ExecutionDetails.vue'

type Project = { id: string; name: string; available: boolean; pipelineEnabled: boolean }
type RequirementType = { id: string; name: string }
type Field = RequirementField & { fixed: boolean; available: boolean; sync: boolean; listVisible: boolean; feishu: boolean }
type Catalog = { revision: number; backfillPending: boolean; fields: Field[] }

const props = defineProps<{ sourceConfigured: boolean }>()
const projects = ref<Project[]>([]), types = ref<RequirementType[]>([])
const projectId = ref(''), typeId = ref('')
const catalog = ref<Catalog>(), draft = ref<Field[]>([])
const busy = ref<'' | 'projects' | 'types' | 'fields' | 'save' | 'backfill'>('')
const error = ref(''), feedback = ref(''), runId = ref(''), detailsOpen = ref(false)
const job = { id: 'requirements', kind: 'REQUIREMENT', name: '需求字段历史补采' }
const project = computed(() => projects.value.find(item => item.id === projectId.value))
const projectPath = computed(() => '/connectors/yunxiao/requirement-fields/projects/' + encodeURIComponent(projectId.value))
const fieldsPath = computed(() => projectPath.value + '/types/' + encodeURIComponent(typeId.value))
const dirty = computed(() => !!catalog.value && draft.value.some((field, index) => {
  const saved = catalog.value!.fields[index]
  return !saved || field.sync !== saved.sync || field.listVisible !== saved.listVisible || field.feishu !== saved.feishu
}))
const canBackfill = computed(() => !!project.value && !busy.value && !dirty.value)

function apply(data: Catalog) {
  catalog.value = data
  draft.value = data.fields.map(field => ({ ...field }))
}

async function loadProjects() {
  if (!props.sourceConfigured || busy.value || dirty.value) return
  busy.value = 'projects'
  error.value = feedback.value = ''
  try {
    const items: Project[] = []
    let page = 1
    while (true) {
      const { data } = await api.get<{ items: Project[]; total: number }>('/projects', { params: { page, pageSize: 200, onboarded: true } })
      items.push(...data.items.filter(item => item.available && item.pipelineEnabled))
      if (page * 200 >= data.total || !data.items.length) break
      page++
    }
    projects.value = items
    if (!items.some(item => item.id === projectId.value)) {
      projectId.value = typeId.value = runId.value = ''
      types.value = []
      catalog.value = undefined
      draft.value = []
    }
  } catch (e) { error.value = explain(e) }
  finally { busy.value = '' }
}

async function chooseProject() {
  typeId.value = runId.value = ''
  catalog.value = undefined
  draft.value = []
  types.value = []
  error.value = feedback.value = ''
  if (!projectId.value) return
  busy.value = 'types'
  try {
    types.value = (await api.get<{ items: RequirementType[] }>(projectPath.value + '/types')).data.items
  } catch (e) { error.value = explain(e) }
  finally { busy.value = '' }
}

async function loadFields() {
  if (!typeId.value || busy.value || dirty.value) return
  error.value = feedback.value = ''
  busy.value = 'fields'
  try { apply((await api.get<Catalog>(fieldsPath.value, { timeout: 120000 })).data) }
  catch (e) { error.value = explain(e) }
  finally { busy.value = '' }
}

function chooseType() {
  catalog.value = undefined
  draft.value = []
  void loadFields()
}

function changeSync(field: Field) {
  if (!field.sync) field.listVisible = field.feishu = false
}

async function save() {
  if (!catalog.value || !dirty.value || busy.value) return
  busy.value = 'save'
  error.value = feedback.value = ''
  try {
    const fields = draft.value.filter(field => !field.fixed && field.sync)
      .map(({ key, sync, listVisible, feishu }) => ({ key, sync, listVisible, feishu }))
    apply((await api.put<Catalog>(fieldsPath.value, { revision: catalog.value.revision, fields }, { timeout: 120000 })).data)
    feedback.value = '需求字段配置已保存。'
  } catch (e) { error.value = explain(e) }
  finally { busy.value = '' }
}

async function backfill() {
  if (!canBackfill.value) return
  busy.value = 'backfill'
  error.value = feedback.value = ''
  try {
    const { data } = await api.post<{ runIds: string[] }>(projectPath.value + '/backfill')
    runId.value = data.runIds[0] || ''
    detailsOpen.value = !!runId.value
    feedback.value = '已提交当前项目的历史补采任务。'
  } catch (e) { error.value = explain(e) }
  finally { busy.value = '' }
}

watch(detailsOpen, open => { if (!open) void loadFields() })
onMounted(loadProjects)
</script>

<template>
  <section class="table-panel requirement-field-panel" aria-labelledby="yunxiao-requirement-fields-title">
    <div class="panel-title">
      <div>
        <h2 id="yunxiao-requirement-fields-title">需求字段配置</h2>
        <p class="field-help">设置需求扩展字段的采集和默认展示。需求列表保留七个固定列，其余列可由用户调整。</p>
      </div>
      <el-button size="small" :disabled="!sourceConfigured || !!busy || dirty" :loading="busy === 'projects'" @click="loadProjects">刷新项目</el-button>
    </div>
    <div class="field-configuration-body">
      <el-alert v-if="!sourceConfigured" title="请先保存云效读取连接器配置。" type="info" :closable="false" />
      <el-alert v-else-if="!projects.length && !busy && !error" title="请在项目管理中接入需要同步的云效项目。" type="info" :closable="false" />
      <div class="field-toolbar">
        <el-select v-model="projectId" filterable aria-label="字段配置项目" placeholder="选择已接入项目"
          :disabled="!projects.length || !!busy || dirty" @change="chooseProject">
          <el-option v-for="item in projects" :key="item.id" :label="item.name" :value="item.id" />
        </el-select>
        <el-select v-model="typeId" filterable aria-label="字段配置需求类型" placeholder="选择需求类型"
          :disabled="!types.length || !!busy || dirty" :loading="busy === 'types'" @change="chooseType">
          <el-option v-for="type in types" :key="type.id" :label="type.name" :value="type.id" />
        </el-select>
        <el-button size="small" :disabled="!projectId || !!busy || dirty" @click="chooseProject">刷新需求类型</el-button>
        <el-button size="small" :disabled="!typeId || !!busy || dirty" :loading="busy === 'fields'" @click="loadFields">获取字段</el-button>
      </div>
      <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon />
      <el-alert v-else-if="feedback" :title="feedback" type="success" :closable="false" show-icon />
      <el-table :data="draft" row-key="key" v-loading="busy === 'fields'" max-height="440" border empty-text="选择项目和需求类型后获取字段">
        <el-table-column type="index" label="编号" width="64" align="center" />
        <el-table-column label="需求字段" min-width="185">
          <template #default="{ row }">
            {{ row.label }} <el-tag v-if="row.fixed" size="small" type="info">基础</el-tag>
            <el-tag v-else-if="!row.available" size="small" type="warning">云效字段已不可用</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="字段类型" width="112">
          <template #default="{ row }">{{ requirementFieldType(row.dataType) }}</template>
        </el-table-column>
        <el-table-column label="同步" width="90" align="center">
          <template #default="{ row }"><el-checkbox v-model="row.sync" :aria-label="'同步' + row.label"
            :disabled="!!busy || row.fixed || (!row.available && !row.sync)" @change="changeSync(row)" /></template>
        </el-table-column>
        <el-table-column label="列表默认展示" width="130" align="center">
          <template #default="{ row }"><el-checkbox v-model="row.listVisible" :aria-label="'展示' + row.label"
            :disabled="!!busy || row.fixed || !row.sync" /></template>
        </el-table-column>
      </el-table>
      <div v-if="project" class="field-toolbar field-footer">
        <el-tag v-if="catalog?.backfillPending" size="small" type="warning">当前项目待补采</el-tag>
        <el-tag v-if="dirty" size="small" type="warning">保存或重置后可切换范围</el-tag>
        <template v-if="catalog">
          <el-button size="small" :disabled="!!busy || !dirty" @click="apply(catalog)">重置修改</el-button>
          <el-button size="small" type="primary" :disabled="!!busy || !dirty" :loading="busy === 'save'" @click="save">保存字段配置</el-button>
        </template>
        <el-button size="small" :disabled="!canBackfill" :loading="busy === 'backfill'" @click="backfill">补采历史需求</el-button>
        <el-button v-if="runId" size="small" @click="detailsOpen = true">查看补采执行</el-button>
      </div>
    </div>
  </section>
  <ExecutionDetails v-model="detailsOpen" :job="job" :initial-run-id="runId" />
</template>

<style scoped>
.requirement-field-panel { margin-bottom: 24px; }
.field-configuration-body { padding: 0 20px 18px; }
.field-toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin: 10px 0; }
.field-toolbar .el-select { width: min(210px, 100%); }
.field-toolbar .el-button + .el-button { margin-left: 0; }
.field-footer { justify-content: flex-end; margin-bottom: 0; }
</style>
