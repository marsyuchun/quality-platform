<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { api, explain, time } from '../api/client'

type SourceField = { key: string; label: string; dataType: 'TEXT' | 'TIMESTAMP' }
type TargetField = {
  fieldId: string
  name: string
  type: number
  uiType: string
  writable: boolean
  property: { options?: { name: string }[] }
}
type Mapping = { sourceKey: string; targetFieldId: string }
type Schema = {
  connectorKey: string
  connectorRevision: number
  configured: boolean
  loaded: boolean
  stale: boolean
  sourceFields: SourceField[]
  targetFields: TargetField[]
  mappings: Mapping[]
  suggestions: Mapping[]
  revision: number
  schemaHash?: string
  tableId?: string
  fetchedAt?: number
}

const props = defineProps<{ connectorRevision?: number; writeConnectorRevision?: number }>()
const path = '/connectors/feishu/requirement-mapping'
const connectorKey = ref('feishu-read')
const selectedRevision = computed(() => connectorKey.value === 'feishu-read'
  ? props.connectorRevision : props.writeConnectorRevision)
const data = ref<Schema>()
const selections = reactive<Record<string, string>>({})
const loading = ref(false), refreshing = ref(false), saving = ref(false)
const error = ref(''), feedback = ref(''), fieldsOpen = ref(false)
const busy = computed(() => loading.value || refreshing.value || saving.value)

const selectedMappings = computed<Mapping[]>(() => Object.entries(selections)
  .filter(([, sourceKey]) => sourceKey).map(([targetFieldId, sourceKey]) => ({ sourceKey, targetFieldId })))
const invalidMappings = computed(() => selectedMappings.value.filter(mapping =>
  !data.value?.sourceFields.some(field => field.key === mapping.sourceKey)
  || !data.value?.targetFields.some(field => field.fieldId === mapping.targetFieldId && field.writable)))
const dirty = computed(() => {
  const saved = data.value?.mappings || []
  return saved.length !== selectedMappings.value.length || selectedMappings.value.some(mapping =>
    !saved.some(item => item.sourceKey === mapping.sourceKey && item.targetFieldId === mapping.targetFieldId))
})

const fieldTypes: Record<number, string> = {
  1: '文本', 2: '数字', 3: '单选', 4: '多选', 5: '日期', 7: '复选框',
  11: '人员', 13: '电话号码', 15: '超链接', 17: '附件', 18: '单向关联', 19: '查找引用',
  20: '公式', 21: '双向关联', 22: '地理位置', 23: '群组',
  1001: '创建时间', 1002: '最后更新时间', 1003: '创建人', 1004: '修改人', 1005: '自动编号', 3001: '按钮',
}
const typeName = (field: TargetField) => fieldTypes[field.type] || field.uiType || String(field.type)
const optionsText = (field: TargetField) => field.property?.options?.map(option => option.name).join('、') || '—'

function stillCurrent(key: string, revision: number | undefined) {
  return connectorKey.value === key && selectedRevision.value === revision
}

function apply(schema: Schema) {
  data.value = schema
  for (const key of Object.keys(selections)) delete selections[key]
  for (const mapping of schema.mappings) selections[mapping.targetFieldId] = mapping.sourceKey
}

async function load() {
  const key = connectorKey.value, revision = selectedRevision.value
  if (revision === undefined) return
  loading.value = true
  error.value = feedback.value = ''
  try {
    const result = await api.get<Schema>(path, { params: { connectorKey: key } })
    if (!stillCurrent(key, revision)) return
    if (result.data.connectorRevision !== revision) {
      error.value = '连接器已变更，请刷新上方连接器配置。'
      return
    }
    apply(result.data)
  } catch (e) {
    if (stillCurrent(key, revision)) error.value = explain(e)
  } finally {
    if (stillCurrent(key, revision)) loading.value = false
  }
  if (stillCurrent(key, revision) && data.value?.configured && !data.value.loaded && !error.value) await refresh()
}

async function refresh() {
  if (busy.value || !data.value?.configured) return
  const key = connectorKey.value, revision = selectedRevision.value
  refreshing.value = true
  error.value = feedback.value = ''
  try {
    const result = await api.post<Schema>(path + '/schema', undefined, { params: { connectorKey: key }, timeout: 120000 })
    if (!stillCurrent(key, revision)) return
    if (result.data.connectorRevision !== revision) {
      error.value = '连接器已变更，请刷新上方连接器配置。'
      return
    }
    apply(result.data)
    feedback.value = '表结构已更新，可进行字段匹配。'
  } catch (e) {
    if (stillCurrent(key, revision)) error.value = explain(e)
  } finally {
    if (stillCurrent(key, revision)) refreshing.value = false
  }
}

function suggest() {
  if (busy.value || !data.value?.loaded) return
  const usedSources = new Set(selectedMappings.value.map(mapping => mapping.sourceKey))
  let count = 0
  for (const mapping of data.value.suggestions) {
    if (!selections[mapping.targetFieldId] && !usedSources.has(mapping.sourceKey)) {
      selections[mapping.targetFieldId] = mapping.sourceKey
      usedSources.add(mapping.sourceKey)
      count++
    }
  }
  error.value = ''
  feedback.value = count ? '已补充 ' + count + ' 项同名匹配，请确认后保存。' : '当前没有可补充的同名匹配，请手动选择。'
}

function clearInvalid() {
  for (const mapping of invalidMappings.value) delete selections[mapping.targetFieldId]
  feedback.value = '失效映射已清理，请确认后保存。'
}

function reset() {
  if (!data.value || busy.value) return
  apply(data.value)
  error.value = ''
  feedback.value = '已恢复已保存的映射。'
}

function hint(field: TargetField) {
  if (!field.writable) return '只读字段'
  const source = data.value?.sourceFields.find(item => item.key === selections[field.fieldId])
  if (!source) return '未映射'
  if (field.type === 1 && source.dataType === 'TEXT') return '文本匹配'
  if (field.type === 5 && source.dataType === 'TIMESTAMP') return '日期匹配'
  if (field.type === 1 && source.dataType === 'TIMESTAMP') return '写入时需格式化日期'
  if (field.type === 3 || field.type === 4) return '写入时需匹配选项值'
  if (field.type === 11) return '写入时需转换人员标识'
  if (field.type === 18 || field.type === 21) return '写入时需匹配关联记录'
  return '写入时需转换字段类型'
}

async function save() {
  if (busy.value || !data.value?.loaded || invalidMappings.value.length) return
  const used = new Set<string>()
  for (const mapping of selectedMappings.value) {
    if (used.has(mapping.sourceKey)) {
      error.value = '同一个平台字段只能映射到一个目标字段。'
      return
    }
    used.add(mapping.sourceKey)
  }
  const key = connectorKey.value, revision = selectedRevision.value
  saving.value = true
  error.value = feedback.value = ''
  try {
    const result = await api.put<Schema>(path, {
      connectorKey: key, revision: data.value.revision, schemaHash: data.value.schemaHash, mappings: selectedMappings.value,
    })
    if (stillCurrent(key, revision)) {
      apply(result.data)
      feedback.value = '需求字段映射已保存。'
    }
  } catch (e) {
    if (stillCurrent(key, revision)) error.value = explain(e)
  } finally {
    if (stillCurrent(key, revision)) saving.value = false
  }
}

watch([connectorKey, selectedRevision], () => {
  data.value = undefined
  for (const key of Object.keys(selections)) delete selections[key]
  fieldsOpen.value = false
  loading.value = refreshing.value = saving.value = false
  void load()
}, { immediate: true })
</script>

<template>
  <section class="requirement-mapping" aria-labelledby="requirement-mapping-title">
    <div class="mapping-heading">
      <div>
        <h3 id="requirement-mapping-title">需求映射表</h3>
        <p>将平台需求字段对应到飞书目标表字段，保存后供后续需求写入使用。</p>
      </div>
      <div class="mapping-tools">
        <el-button size="small" :disabled="busy || !data?.configured || dirty" :loading="refreshing" @click="refresh">获取表结构</el-button>
        <el-button size="small" :disabled="busy || !data?.loaded" @click="fieldsOpen = true">查看表结构</el-button>
        <el-button size="small" :disabled="busy || !data?.loaded" @click="suggest">同名匹配</el-button>
        <el-button size="small" :disabled="busy || !dirty" @click="reset">重置修改</el-button>
        <el-button size="small" type="primary" :loading="saving" :disabled="busy || !data?.loaded || !dirty || !!invalidMappings.length" @click="save">保存映射</el-button>
      </div>
    </div>
    <div class="mapping-target">
      <label for="requirement-target-connector">目标表结构来源</label>
      <el-select v-model="connectorKey" id="requirement-target-connector" :disabled="busy" aria-label="目标表结构来源">
        <el-option label="飞书读取连接器" value="feishu-read" />
        <el-option label="飞书写入连接器" value="feishu-write" />
      </el-select>
      <span v-if="data?.loaded">{{ data.targetFields.length }} 个目标字段 · 已匹配 {{ selectedMappings.length }} 项</span>
      <el-tag v-if="dirty" type="warning" size="small">待保存</el-tag>
    </div>
    <p v-if="data?.loaded" class="help-text">
      目标表 {{ data.tableId }} · 结构获取时间 {{ time(data.fetchedAt) }}。映射绑定此目标表，后续写入连接器应指向同一表。
    </p>
    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon />
    <el-alert v-else-if="feedback" :title="feedback" type="success" :closable="false" show-icon />
    <el-alert v-if="data && !data.configured" title="请将所选飞书连接器配置为目标多维表格。" type="info" :closable="false" />
    <div v-if="invalidMappings.length" class="invalid-mappings">
      <span>有 {{ invalidMappings.length }} 项映射字段已移除或已变为只读，请清理后重新匹配。</span>
      <el-button size="small" :disabled="busy" @click="clearInvalid">清理失效映射</el-button>
    </div>
    <el-table :data="data?.targetFields || []" v-loading="loading || refreshing" row-key="fieldId" border
      empty-text="获取目标表结构后开始匹配字段">
      <el-table-column prop="name" label="飞书目标字段" min-width="160" show-overflow-tooltip />
      <el-table-column label="目标字段类型" width="130">
        <template #default="{ row }">{{ typeName(row) }}</template>
      </el-table-column>
      <el-table-column label="平台需求字段" min-width="260">
        <template #default="{ row }">
          <el-select v-model="selections[row.fieldId]" clearable filterable
            :disabled="busy || !row.writable" :aria-label="'匹配平台字段：' + row.name"
            :placeholder="row.writable ? '选择对应的平台需求字段' : '只读字段'">
            <el-option v-for="field in data?.sourceFields || []" :key="field.key" :value="field.key"
              :label="field.label + (field.dataType === 'TIMESTAMP' ? '（日期时间）' : '（文本）')"
              :disabled="selectedMappings.some(mapping => mapping.sourceKey === field.key && mapping.targetFieldId !== row.fieldId)" />
          </el-select>
        </template>
      </el-table-column>
      <el-table-column label="匹配说明" min-width="210">
        <template #default="{ row }"><span :class="{ 'mapping-hint': selections[row.fieldId] && hint(row).includes('需') }">{{ hint(row) }}</span></template>
      </el-table-column>
    </el-table>
  </section>

  <el-dialog v-model="fieldsOpen" title="飞书目标表结构" width="920px">
    <el-table :data="data?.targetFields || []" max-height="520" border>
      <el-table-column prop="name" label="字段名称" min-width="160" />
      <el-table-column prop="fieldId" label="字段标识" min-width="150" />
      <el-table-column label="字段类型" width="120"><template #default="{ row }">{{ typeName(row) }}</template></el-table-column>
      <el-table-column label="写入属性" width="90"><template #default="{ row }">{{ row.writable ? '可写' : '只读' }}</template></el-table-column>
      <el-table-column label="可选值" min-width="180" show-overflow-tooltip><template #default="{ row }">{{ optionsText(row) }}</template></el-table-column>
    </el-table>
  </el-dialog>
</template>

<style scoped>
.requirement-mapping { padding: 0 20px 20px; }
.mapping-heading { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px; }
.mapping-heading h3 { margin: 0; font-size: 15px; }
.mapping-heading p { margin: 7px 0 14px; font-size: 12px; color: #63778d; }
.mapping-tools { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 14px; }
.mapping-tools :deep(.el-button + .el-button) { margin-left: 0; }
.mapping-target { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: 12px; font-size: 13px; }
.mapping-target .el-select { width: 210px; }
.mapping-target > span { color: #63778d; }
.mapping-hint { color: #a86b0b; }
.invalid-mappings { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; color: #a86b0b; margin-bottom: 12px; }
</style>
