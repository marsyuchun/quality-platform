<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import ConnectorCard from '../components/ConnectorCard.vue'
import ConnectorEditor from '../components/ConnectorEditor.vue'
import ConnectorMappings from '../components/ConnectorMappings.vue'
import PageHeading from '../components/PageHeading.vue'
import { api, explain } from '../api/client'

type Config = {
  configured?: boolean
  verified?: boolean
  verifiedAt?: number | null
  revision?: number
  id?: string
  configVersion?: number
  sourceConfigured?: boolean
  sourceId?: string
  edition?: string
  organizationId?: string
  baseUrl?: string
  appId?: string
  tableType?: 'SHEET' | 'BITABLE'
  documentToken?: string
  tableId?: string
  message?: string
}

function connector(kind: string, title: string, description: string) {
  return reactive({
    kind, title, description, path: kind === 'yunxiao-read' ? '/source' : '/connectors/' + kind,
    config: {} as Config, loaded: false, loading: false, busy: '' as '' | 'save' | 'verify',
    error: '', feedback: '',
  })
}
type Connector = ReturnType<typeof connector>

const route = useRoute()
const provider = computed(() => route.matched.at(-1)?.path === '/connectors/yunxiao' ? 'yunxiao' : 'feishu')
const cloudRead = connector('yunxiao-read', '云效读取连接器', '供现有项目、需求与关联系统任务读取。')
const cloudWrite = connector('yunxiao-write', '云效写入连接器', '沿用读取连接器的组织和接入点，使用独立写入令牌。')
const cloudCards = [cloudRead, cloudWrite]
const feishuCards = [
  connector('feishu-read', '飞书读取连接器', '连接自建应用有权读取的目标表格。'),
  connector('feishu-write', '飞书写入连接器', '配置写入目标表格及应用凭据。'),
]
const cards = computed(() => provider.value === 'yunxiao' ? cloudCards : feishuCards)
const editing = ref<Connector | null>(null)

function canEdit(card: Connector) {
  return card.loaded && !card.loading && !card.busy
}

async function load(card: Connector, checkVersion = false) {
  card.loading = true
  try {
    const { data } = await api.get<Config>(card.path)
    const current = card.config
    if (checkVersion && (data.revision !== current.revision || data.sourceId !== current.sourceId
      || data.id !== current.id || data.configVersion !== current.configVersion)) {
      card.feedback = ''
      card.error = '连接器配置已变更，请重新测试。'
    }
    card.config = data
    card.loaded = true
  } catch (error) {
    card.loaded = false
    card.error ||= explain(error)
  } finally {
    card.loading = false
  }
}

function reload() {
  for (const card of cards.value) {
    if (card.busy || card.loading) continue
    card.error = card.feedback = ''
    void load(card)
  }
}
watch(provider, () => { editing.value = null; reload() }, { immediate: true })

function edit(card: Connector) {
  if (!canEdit(card)) return
  card.error = card.feedback = ''
  editing.value = card
}

async function save(body: Record<string, string>) {
  const card = editing.value
  if (!card || !canEdit(card)) return
  const payload = card === cloudRead ? body : { ...body, revision: card.config.revision }
  card.busy = 'save'
  card.error = card.feedback = ''
  try {
    card.config = (await api.put<Config>(card.path, payload)).data
    card.feedback = '配置已保存，可以测试连接。'
    if (editing.value === card) editing.value = null
    if (card === cloudRead && !cloudWrite.busy) void load(cloudWrite)
  } catch (error) {
    card.error = explain(error)
  } finally {
    card.busy = ''
  }
}

async function verify(card: Connector) {
  if (!canEdit(card) || !card.config.configured) return
  card.busy = 'verify'
  card.error = card.feedback = ''
  try {
    const { data } = await api.post<Config>(card.path + '/verify', undefined, { timeout: 120000 })
    card.feedback = data.message || '连接测试通过。'
  } catch (error) {
    card.error = explain(error)
  } finally {
    await load(card, true)
    card.busy = ''
  }
}
</script>

<template>
  <PageHeading :title="provider === 'yunxiao' ? '云效连接器' : '飞书连接器'" section="连接器管理"
    description="管理读取与写入连接器，以及来源对象与目标对象的字段对应关系。">
    <el-button @click="reload">刷新连接器</el-button>
  </PageHeading>

  <section class="connector-section" aria-labelledby="connector-section-title">
    <h2 id="connector-section-title">连接器配置</h2>
    <div class="connector-grid">
      <ConnectorCard v-for="card in cards" :key="card.kind" :state="card">
        <dl v-if="provider === 'yunxiao'" class="connector-details">
          <div><dt>云效版本</dt><dd>{{ card.config.edition === 'REGION' ? 'Region 版' : card.config.edition === 'CENTRAL' ? '中心版' : '—' }}</dd></div>
          <div><dt>服务接入点</dt><dd>{{ card.config.baseUrl || '—' }}</dd></div>
          <div><dt>组织标识</dt><dd>{{ card.config.organizationId || '—' }}</dd></div>
        </dl>
        <dl v-else class="connector-details">
          <div><dt>应用标识</dt><dd>{{ card.config.appId || '—' }}</dd></div>
          <div><dt>表格类型</dt><dd>{{ card.config.tableType === 'BITABLE' ? '多维表格' : card.config.tableType === 'SHEET' ? '电子表格' : '—' }}</dd></div>
          <div><dt>目标表标识</dt><dd>{{ card.config.tableId || '—' }}</dd></div>
        </dl>
        <template #actions>
          <el-button size="small" type="primary" plain :disabled="!canEdit(card)" @click="edit(card)">编辑</el-button>
          <el-button size="small" :disabled="!canEdit(card) || !card.config.configured"
            :loading="card.busy === 'verify'" @click="verify(card)">测试连接</el-button>
        </template>
      </ConnectorCard>
    </div>
  </section>

  <ConnectorMappings :key="provider" :provider="provider" :connector-revision="feishuCards[0]?.config.revision"
    :write-connector-revision="feishuCards[1]?.config.revision" />
  <ConnectorEditor v-if="editing" :key="editing.kind" :kind="editing.kind" :title="editing.title"
    :config="editing.config" :saving="editing.busy === 'save'" :error="editing.error"
    @save="save" @close="editing = null" />
</template>

<style scoped>
.connector-section { margin-bottom: 24px; }
.connector-section > h2 { margin: 0 0 14px; }
.connector-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 16px; }
.connector-details { margin: 0; display: grid; gap: 9px; font-size: 12px; }
.connector-details > div { display: grid; grid-template-columns: 66px minmax(0, 1fr); gap: 6px; }
.connector-details dt { color: #63778d; }
.connector-details dd { margin: 0; overflow-wrap: anywhere; }
@media (max-width: 1120px) {
  .connector-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 680px) {
  .connector-grid { grid-template-columns: minmax(0, 1fr); }
}
</style>
