<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessageBox } from 'element-plus'
import { api, explain, time } from '../api/client'
import FeishuRequirementMapping from './FeishuRequirementMapping.vue'

type Field = { source: string; target: string }
type MappingInput = { name: string; sourceObject: string; targetObject: string; fields: Field[] }
type Mapping = MappingInput & { id: string; revision: number; updatedAt: number }
type Draft = MappingInput & { id?: string; revision?: number }

const props = defineProps<{ provider: 'yunxiao' | 'feishu'; connectorRevision?: number; writeConnectorRevision?: number }>()
const path = '/connector-mappings/' + props.provider
const pageSize = 20
const items = ref<Mapping[]>([])
const page = ref(1)
const total = ref(0)
const loading = ref(false)
const error = ref('')
const feedback = ref('')
const draft = ref<Draft | null>(null)
const saveError = ref('')
const saving = ref(false)
const deleting = ref(false)
const emptyField = (): Field => ({ source: '', target: '' })

async function load() {
  loading.value = true
  error.value = ''
  try {
    const { data } = await api.get<{ items: Mapping[]; total: number; page: number }>(path, { params: { page: page.value } })
    items.value = data.items
    total.value = data.total
    page.value = data.page
  } catch (e) {
    error.value = explain(e)
  } finally {
    loading.value = false
  }
}

function edit(row?: Mapping) {
  saveError.value = feedback.value = ''
  draft.value = row
    ? { ...row, fields: row.fields.map(field => ({ ...field })) }
    : { name: '', sourceObject: '', targetObject: '', fields: [emptyField()] }
}

async function save() {
  const current = draft.value
  if (!current || saving.value) return
  const fields = current.fields.map(field => ({ source: field.source.trim(), target: field.target.trim() }))
  const name = current.name.trim(), sourceObject = current.sourceObject.trim(), targetObject = current.targetObject.trim()
  if (!name || !sourceObject || !targetObject || fields.some(field => !field.source || !field.target)) {
    saveError.value = '请填写映射名称、来源与目标对象，以及每组字段。'
    return
  }
  saveError.value = ''
  saving.value = true
  try {
    const payload = { name, sourceObject, targetObject, fields }
    if (current.id) await api.put(path + '/' + current.id, { ...payload, revision: current.revision })
    else await api.post(path, payload)
    draft.value = null
    feedback.value = '映射表已保存。'
    page.value = 1
    await load()
  } catch (e) {
    saveError.value = explain(e)
  } finally {
    saving.value = false
  }
}

async function remove(row: Mapping) {
  if (deleting.value) return
  deleting.value = true
  try {
    await ElMessageBox.confirm('删除映射表「' + row.name + '」？', '删除映射表', {
      type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消',
    })
    await api.delete(path + '/' + row.id, { params: { revision: row.revision } })
    feedback.value = '映射表已删除。'
    if (items.value.length === 1 && page.value > 1) page.value--
    await load()
  } catch (e) {
    if (e !== 'cancel' && e !== 'close') error.value = explain(e)
  } finally {
    deleting.value = false
  }
}

onMounted(load)
</script>

<template>
  <section class="table-panel" aria-labelledby="mapping-section-title">
    <div class="panel-title">
      <div>
        <h2 id="mapping-section-title">映射表配置</h2>
        <p class="mapping-caption">维护来源对象与目标对象之间的字段对应关系。</p>
      </div>
      <div class="mapping-actions">
        <el-button size="small" :disabled="loading || deleting" @click="load">刷新</el-button>
        <el-button size="small" type="primary" :disabled="loading || deleting" @click="edit()">新增映射表</el-button>
      </div>
    </div>
    <FeishuRequirementMapping v-if="provider === 'feishu'" :connector-revision="connectorRevision"
      :write-connector-revision="writeConnectorRevision" />
    <h3 v-if="provider === 'feishu'" class="custom-mapping-title">自定义映射表</h3>
    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon />
    <el-alert v-else-if="feedback" :title="feedback" type="success" :closable="false" show-icon />
    <el-table :data="items" v-loading="loading" empty-text="暂无映射表，点击「新增映射表」开始配置" row-key="id">
      <el-table-column prop="name" label="映射名称" min-width="140" show-overflow-tooltip />
      <el-table-column prop="sourceObject" label="来源对象" min-width="125" show-overflow-tooltip />
      <el-table-column prop="targetObject" label="目标对象" min-width="125" show-overflow-tooltip />
      <el-table-column label="字段数" width="80">
        <template #default="{ row }">{{ row.fields.length }}</template>
      </el-table-column>
      <el-table-column label="更新时间" width="172">
        <template #default="{ row }">{{ time(row.updatedAt) }}</template>
      </el-table-column>
      <el-table-column label="操作" width="130">
        <template #default="{ row }">
          <el-button link type="primary" :disabled="deleting" @click="edit(row)">编辑</el-button>
          <el-button link type="danger" :disabled="deleting" @click="remove(row)">删除</el-button>
        </template>
      </el-table-column>
    </el-table>
    <div v-if="total > pageSize" class="pagination">
      <el-pagination v-model:current-page="page" :page-size="pageSize" :total="total" :disabled="loading || deleting"
        layout="prev, pager, next" @current-change="load" />
    </div>
  </section>

  <el-dialog v-if="draft" :model-value="true" :title="draft.id ? '编辑映射表' : '新增映射表'"
    width="650px" :show-close="!saving" :close-on-press-escape="!saving" :close-on-click-modal="false"
    @update:model-value="!$event && (draft = null)">
    <el-alert v-if="saveError" :title="saveError" type="error" :closable="false" show-icon />
    <el-form label-position="top" :disabled="saving" @submit.prevent="save">
      <el-form-item label="映射名称" required><el-input v-model="draft.name" maxlength="128" /></el-form-item>
      <el-form-item label="来源对象" required><el-input v-model="draft.sourceObject" maxlength="128" placeholder="例如：云效需求" /></el-form-item>
      <el-form-item label="目标对象" required><el-input v-model="draft.targetObject" maxlength="128" placeholder="例如：飞书需求表" /></el-form-item>
      <fieldset class="mapping-fields">
        <legend>字段对应关系</legend>
        <div v-for="(field, index) in draft.fields" :key="index" class="mapping-field">
          <el-input v-model="field.source" :aria-label="'来源字段 ' + (index + 1)" placeholder="来源字段" maxlength="128" />
          <el-input v-model="field.target" :aria-label="'目标字段 ' + (index + 1)" placeholder="目标字段" maxlength="128" />
          <el-button link type="danger" :disabled="saving || draft.fields.length === 1"
            @click="draft.fields.splice(index, 1)">移除</el-button>
        </div>
        <el-button plain size="small" :disabled="saving || draft.fields.length >= 40"
          @click="draft.fields.push(emptyField())">添加字段</el-button>
      </fieldset>
    </el-form>
    <template #footer>
      <el-button :disabled="saving" @click="draft = null">取消</el-button>
      <el-button type="primary" :loading="saving" @click="save">保存映射表</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.panel-title, .mapping-actions { flex-wrap: wrap; }
.mapping-actions { display: flex; gap: 8px; }
.mapping-actions :deep(.el-button + .el-button) { margin-left: 0; }
.mapping-caption { color: #63778d; font-size: 12px; margin: 6px 0 0; }
.mapping-fields { padding: 0; margin: 0; border: 0; min-width: 0; }
.mapping-fields legend { padding: 0; margin-bottom: 10px; }
.mapping-field { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) auto; gap: 8px; margin-bottom: 10px; }
.custom-mapping-title { margin: 0; padding: 18px 20px; font-size: 14px; border-top: 1px solid #edf1f5; }
</style>
