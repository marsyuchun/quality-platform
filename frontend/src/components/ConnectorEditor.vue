<script setup lang="ts">
import { reactive, ref } from 'vue'
import type { FeishuDocument } from '../api/feishu'

type DocumentDraft = FeishuDocument & { id: number; link: string; linkHelp: string }

const props = defineProps<{
  title: string
  config: {
    configured?: boolean
    appId?: string
    documents?: FeishuDocument[]
  }
  saving: boolean
  error: string
}>()
const emit = defineEmits<{ close: []; save: [body: Record<string, string | FeishuDocument[]>] }>()

const form = reactive({
  appId: props.config.appId || '',
  appSecret: '',
  documents: (props.config.documents || []).map((document, id): DocumentDraft => ({ ...document, id, link: '', linkHelp: '' })),
})
const issue = ref('')
let nextDocumentId = form.documents.length
const identifier = /^[A-Za-z0-9_-]{1,128}$/

function addDocument() {
  form.documents.push({ id: nextDocumentId++, name: '', tableType: 'BITABLE', documentToken: '', defaultTableId: '', link: '', linkHelp: '' })
}

function recognizeLink(document: DocumentDraft) {
  issue.value = document.linkHelp = ''
  try {
    const url = new URL(document.link.trim())
    const parts = url.pathname.match(/^\/(sheets|base)\/([A-Za-z0-9_-]{1,128})\/?$/)
    if (url.protocol !== 'https:' || url.username || url.password
      || !(url.hostname === 'feishu.cn' || url.hostname.endsWith('.feishu.cn')) || !parts) throw new Error()
    const type = parts[1] === 'sheets' ? 'SHEET' : 'BITABLE'
    const defaultTableId = url.searchParams.get(type === 'SHEET' ? 'sheet' : 'table') || ''
    if (defaultTableId && !identifier.test(defaultTableId)) throw new Error()
    Object.assign(document, { tableType: type, documentToken: parts[2], defaultTableId })
    document.linkHelp = type === 'SHEET' && !defaultTableId ? '已识别文档，请补充工作表标识。' : '已识别目标文档。'
  } catch {
    issue.value = '请输入飞书表格直链，或手动填写文档和目标表标识。'
  }
}

function submit() {
  if (props.saving) return
  issue.value = ''
  const appId = form.appId.trim(), appSecret = form.appSecret.trim()
  if (!identifier.test(appId) || (!appSecret && (!props.config.configured || appId !== props.config.appId))) {
    issue.value = '请填写有效的应用标识和应用密钥。'
    return
  }
  const documents = form.documents.map(document => {
    const documentToken = document.documentToken.trim()
    return { name: document.name.trim() || documentToken, tableType: document.tableType, documentToken,
      defaultTableId: document.defaultTableId.trim() }
  })
  const invalidIndex = documents.findIndex(document => !identifier.test(document.documentToken)
    || (document.tableType === 'SHEET' || document.defaultTableId) && !identifier.test(document.defaultTableId))
  if (invalidIndex !== -1) {
    issue.value = `请检查第 ${invalidIndex + 1} 个文档的文档标识和表标识。`
    return
  }
  if (new Set(documents.map(document => document.documentToken)).size !== documents.length) {
    issue.value = '目标文档标识重复，每个文档登记一次即可。'
    return
  }
  emit('save', { appId, appSecret, documents })
}
</script>

<template>
  <el-dialog :model-value="true" :title="'编辑' + title" width="min(740px, 94vw)" :show-close="!saving"
    :close-on-press-escape="!saving" :close-on-click-modal="false" @update:model-value="!$event && emit('close')">
    <el-alert v-if="issue || error" :title="issue || error" type="error" :closable="false" show-icon />
    <el-form label-position="top" :disabled="saving" @submit.prevent="submit">
      <el-form-item label="应用标识" required>
        <el-input v-model="form.appId" placeholder="飞书自建应用的标识" maxlength="128" />
      </el-form-item>
      <el-form-item label="应用密钥" :required="!config.configured">
        <el-input v-model="form.appSecret" type="password" autocomplete="new-password" maxlength="4096" show-password
          :placeholder="config.configured ? '同一应用留空可保留原密钥' : '请输入应用密钥'" />
        <p class="field-help">自建应用需启用请求体密钥认证（client_secret_post）。</p>
      </el-form-item>
      <div class="document-heading">
        <div>
          <h3>目标文档</h3>
          <p class="field-help">请在飞书为此应用授予各个目标文档的访问权限。</p>
        </div>
        <el-button plain size="small" :disabled="form.documents.length >= 100" @click="addDocument">添加目标文档</el-button>
      </div>
      <div class="document-list">
        <fieldset v-for="(document, index) in form.documents" :key="document.id" class="document-editor">
          <legend>文档 {{ index + 1 }}</legend>
          <div class="document-name">
            <el-form-item label="显示名称">
              <el-input v-model="document.name" placeholder="例如：产品需求库" maxlength="128" />
            </el-form-item>
            <el-button link type="danger" :aria-label="'移除文档 ' + (index + 1)" @click="form.documents.splice(index, 1)">移除</el-button>
          </div>
          <el-form-item label="飞书表格链接（选填）">
            <div class="table-link">
              <el-input v-model="document.link" placeholder="粘贴表格直链，或在下方手动填写" maxlength="2048" />
              <el-button :disabled="!document.link.trim()" @click="recognizeLink(document)">识别链接</el-button>
            </div>
            <p v-if="document.linkHelp" class="field-help">{{ document.linkHelp }}</p>
          </el-form-item>
          <div class="document-fields">
            <el-form-item label="文档类型" required>
              <el-select v-model="document.tableType">
                <el-option label="多维表格" value="BITABLE" />
                <el-option label="电子表格" value="SHEET" />
              </el-select>
            </el-form-item>
            <el-form-item :label="document.tableType === 'SHEET' ? '电子表格标识' : '多维表格标识'" required>
              <el-input v-model="document.documentToken" placeholder="文档标识" maxlength="128" />
            </el-form-item>
            <el-form-item :label="document.tableType === 'SHEET' ? '工作表标识' : '默认数据表标识'" :required="document.tableType === 'SHEET'">
              <el-input v-model="document.defaultTableId" :placeholder="document.tableType === 'SHEET' ? '链接中的 sheet 参数' : '链接中的 table 参数，可留空'" maxlength="128" />
            </el-form-item>
          </div>
        </fieldset>
      </div>
    </el-form>
    <template #footer>
      <el-button :disabled="saving" @click="emit('close')">取消</el-button>
      <el-button type="primary" :loading="saving" @click="submit">保存配置</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.table-link { display: flex; flex-wrap: wrap; gap: 8px; width: 100%; }
.table-link .el-input { flex: 1 1 170px; }
.document-heading, .document-name { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
.document-heading h3 { margin: 0; font-size: 14px; }
.document-list { max-height: 48vh; overflow-y: auto; }
.document-editor { margin: 12px 0; padding: 10px 12px 0; border: 1px solid #e4e7ed; border-radius: 4px; min-width: 0; }
.document-name > .el-form-item { flex: 1; }
.document-fields { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 0 12px; }
</style>
