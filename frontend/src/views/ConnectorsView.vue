<script setup lang="ts">
import { onMounted, reactive, ref, computed } from 'vue'
import ConnectorCard from '../components/ConnectorCard.vue'
import ConnectorEditor from '../components/ConnectorEditor.vue'
import PageHeading from '../components/PageHeading.vue'
import { api, query, explain } from '../api/client'
import type { FeishuDocument } from '../api/feishu'

type Config = {
  configured?: boolean
  verified?: boolean
  verifiedAt?: number | null
  revision?: number
  appId?: string
  documents?: FeishuDocument[]
  message?: string
}

const path = '/connectors/feishu'
const card = reactive({
  title: '飞书连接器', description: '一套飞书应用凭据连接多个已授权文档。',
  config: {} as Config, loaded: false, loading: false, busy: '' as '' | 'save' | 'verify',
  error: '', feedback: '',
})
const canEdit = computed(() => card.loaded && !card.loading && !card.busy)
const editing = ref(false)

async function load(checkVersion = false) {
  card.loading = true
  try {
    const { data } = await query<Config>(path)
    if (checkVersion && data.revision !== card.config.revision) {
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
  if (card.busy || card.loading) return
  card.error = card.feedback = ''
  void load()
}
onMounted(reload)

function edit() {
  if (!canEdit.value) return
  card.error = card.feedback = ''
  editing.value = true
}

async function save(body: Record<string, string | FeishuDocument[]>) {
  if (!editing.value || !canEdit.value) return
  card.busy = 'save'
  card.error = card.feedback = ''
  try {
    card.config = (await api.put<Config>(path, { ...body, revision: card.config.revision })).data
    card.feedback = '配置已保存，可以测试连接。'
    editing.value = false
  } catch (error) {
    card.error = explain(error)
  } finally {
    card.busy = ''
  }
}

async function verify() {
  if (!canEdit.value || !card.config.configured) return
  card.busy = 'verify'
  card.error = card.feedback = ''
  try {
    const { data } = await api.post<Config>(path + '/verify', undefined, { timeout: 120000 })
    card.feedback = data.message || '连接测试通过。'
  } catch (error) {
    card.error = explain(error)
  } finally {
    await load(true)
    card.busy = ''
  }
}
</script>

<template>
  <PageHeading title="飞书连接器" section="连接器管理" description="配置飞书应用凭据和目标文档，测试连接状态。">
    <el-button @click="reload">刷新连接器</el-button>
  </PageHeading>

  <section class="connector-section" aria-labelledby="connector-section-title">
    <h2 id="connector-section-title">连接器配置</h2>
    <div class="connector-grid">
      <ConnectorCard :state="card">
        <dl class="connector-details">
          <div><dt>应用标识</dt><dd>{{ card.config.appId || '—' }}</dd></div>
          <div><dt>目标文档</dt><dd>{{ card.config.documents?.length || 0 }} 个</dd></div>
        </dl>
        <template #actions>
          <el-button size="small" type="primary" plain :disabled="!canEdit" @click="edit">编辑</el-button>
          <el-button size="small" :disabled="!canEdit || !card.config.configured"
            :loading="card.busy === 'verify'" @click="verify">测试连接</el-button>
        </template>
      </ConnectorCard>
    </div>
  </section>

  <ConnectorEditor v-if="editing" :title="card.title" :config="card.config" :saving="card.busy === 'save'"
    :error="card.error" @save="save" @close="editing = false" />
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
