<script setup lang="ts">
import { reactive, ref } from 'vue'

const props = defineProps<{
  kind: string
  title: string
  config: {
    configured?: boolean
    sourceConfigured?: boolean
    sourceId?: string
    edition?: string
    organizationId?: string
    baseUrl?: string
    appId?: string
    tableType?: 'SHEET' | 'BITABLE'
    documentToken?: string
    tableId?: string
  }
  saving: boolean
  error: string
}>()
const emit = defineEmits<{ close: []; save: [body: Record<string, string>] }>()

const centralEndpoint = 'https://openapi-rdc.aliyuncs.com'
const cloudRead = props.kind === 'yunxiao-read'
const cloudWrite = props.kind === 'yunxiao-write'
const form = reactive({
  edition: props.config.edition || 'CENTRAL',
  organizationId: props.config.organizationId || '',
  baseUrl: props.config.baseUrl || centralEndpoint,
  token: '',
  appId: props.config.appId || '',
  appSecret: '',
  tableType: props.config.tableType || 'SHEET',
  documentToken: props.config.documentToken || '',
  tableId: props.config.tableId || '',
  link: '',
})
const issue = ref('')
const linkHelp = ref('')

function changeEdition() {
  if (form.edition === 'CENTRAL') form.baseUrl = centralEndpoint
  else if (form.baseUrl === centralEndpoint) form.baseUrl = ''
}

function recognizeLink() {
  issue.value = linkHelp.value = ''
  try {
    const url = new URL(form.link.trim())
    const parts = url.pathname.match(/^\/(sheets|base)\/([A-Za-z0-9_-]{1,128})\/?$/)
    if (url.protocol !== 'https:' || url.username || url.password
      || !(url.hostname === 'feishu.cn' || url.hostname.endsWith('.feishu.cn')) || !parts) throw new Error()
    const type = parts[1] === 'sheets' ? 'SHEET' : 'BITABLE'
    const tableId = url.searchParams.get(type === 'SHEET' ? 'sheet' : 'table') || ''
    if (tableId && !/^[A-Za-z0-9_-]{1,128}$/.test(tableId)) throw new Error()
    Object.assign(form, { tableType: type, documentToken: parts[2], tableId })
    if (!tableId) linkHelp.value = '已识别文档，请补充目标表标识。'
  } catch {
    issue.value = '请输入飞书表格直链，或手动填写文档和目标表标识。'
  }
}

function submit() {
  if (props.saving) return
  issue.value = ''
  if (cloudRead) {
    const baseUrl = form.baseUrl.trim(), organizationId = form.organizationId.trim()
    if (!baseUrl || (form.edition === 'CENTRAL' && !organizationId)) {
      issue.value = '请填写服务接入点和中心版组织标识。'
      return
    }
    emit('save', { edition: form.edition, baseUrl, organizationId, token: form.token.trim() })
  } else if (cloudWrite) {
    if (!props.config.sourceId) return
    if (!form.token.trim() && !props.config.configured) {
      issue.value = '请输入写入令牌。'
      return
    }
    emit('save', { sourceId: props.config.sourceId, token: form.token.trim() })
  } else {
    const appId = form.appId.trim(), documentToken = form.documentToken.trim(), tableId = form.tableId.trim()
    if (!appId || !documentToken || !tableId) {
      issue.value = '请填写应用标识、文档标识和目标表标识。'
      return
    }
    emit('save', { appId, appSecret: form.appSecret.trim(), tableType: form.tableType, documentToken, tableId })
  }
}
</script>

<template>
  <el-dialog :model-value="true" :title="'编辑' + title" width="580px" :show-close="!saving"
    :close-on-press-escape="!saving" :close-on-click-modal="false" @update:model-value="!$event && emit('close')">
    <el-alert v-if="issue || error" :title="issue || error" type="error" :closable="false" show-icon />
    <el-form label-position="top" :disabled="saving" @submit.prevent="submit">
      <template v-if="cloudRead">
        <el-form-item label="云效版本" required>
          <el-select v-model="form.edition" @change="changeEdition">
            <el-option label="中心版" value="CENTRAL" />
            <el-option label="Region 版" value="REGION" />
          </el-select>
        </el-form-item>
        <el-form-item v-if="form.edition === 'CENTRAL'" label="组织标识" required>
          <el-input v-model="form.organizationId" placeholder="在云效组织管理后台获取" maxlength="128" />
        </el-form-item>
        <el-form-item label="服务接入点" required>
          <el-input v-model="form.baseUrl" maxlength="512"
            :placeholder="form.edition === 'CENTRAL' ? centralEndpoint : 'https://你的云效实例访问域名'" />
          <p v-if="form.edition === 'CENTRAL'" class="field-help">
            中心版使用官方接入点 {{ centralEndpoint }}。
            <el-button v-if="form.baseUrl !== centralEndpoint" link type="primary" @click="form.baseUrl = centralEndpoint">使用官方接入点</el-button>
          </p>
          <p v-else class="field-help">Region 版填写实例访问域名。</p>
        </el-form-item>
        <el-form-item label="读取令牌" :required="!config.configured">
          <el-input v-model="form.token" type="password" show-password autocomplete="new-password" maxlength="4096"
            :placeholder="config.configured ? '同一数据源留空可保留原令牌' : '请输入具备项目与工作项只读权限的令牌'" />
          <p class="field-help">令牌加密保存，现有云效任务通过此连接器读取。</p>
        </el-form-item>
      </template>
      <template v-else-if="cloudWrite">
        <el-alert v-if="!config.sourceConfigured" title="请先保存云效读取连接器配置。" type="info" :closable="false" />
        <el-form-item v-else label="写入令牌" :required="!config.configured">
          <el-input v-model="form.token" type="password" show-password autocomplete="new-password" maxlength="4096"
            :placeholder="config.configured ? '留空可保留原令牌' : '请输入独立的写入令牌'" />
          <p class="field-help">沿用读取连接器的组织和接入点，写入令牌独立加密保存。</p>
        </el-form-item>
      </template>
      <template v-else>
        <el-form-item label="应用标识" required>
          <el-input v-model="form.appId" placeholder="飞书自建应用的标识" maxlength="128" />
        </el-form-item>
        <el-form-item label="应用密钥" :required="!config.configured">
          <el-input v-model="form.appSecret" type="password" autocomplete="new-password" maxlength="4096" show-password
            :placeholder="config.configured ? '同一应用留空可保留原密钥' : '请输入应用密钥'" />
          <p class="field-help">自建应用需启用请求体密钥认证（client_secret_post）。</p>
        </el-form-item>
        <el-form-item label="飞书表格链接（选填）">
          <div class="table-link">
            <el-input v-model="form.link" placeholder="粘贴表格直链，或在下方手动填写" maxlength="2048" />
            <el-button :disabled="saving || !form.link.trim()" @click="recognizeLink">识别链接</el-button>
          </div>
          <p v-if="linkHelp" class="field-help">{{ linkHelp }}</p>
        </el-form-item>
        <el-form-item label="表格类型" required>
          <el-select v-model="form.tableType">
            <el-option label="电子表格" value="SHEET" />
            <el-option label="多维表格" value="BITABLE" />
          </el-select>
        </el-form-item>
        <el-form-item :label="form.tableType === 'SHEET' ? '电子表格标识' : '多维表格标识'" required>
          <el-input v-model="form.documentToken" placeholder="填写文档标识" maxlength="128" />
        </el-form-item>
        <el-form-item :label="form.tableType === 'SHEET' ? '工作表标识' : '数据表标识'" required>
          <el-input v-model="form.tableId" :placeholder="form.tableType === 'SHEET' ? '链接中的 sheet 参数' : '链接中的 table 参数'" maxlength="128" />
          <p class="field-help">请在飞书为应用授权访问目标文档。</p>
        </el-form-item>
      </template>
    </el-form>
    <template #footer>
      <el-button :disabled="saving" @click="emit('close')">取消</el-button>
      <el-button type="primary" :disabled="cloudWrite && !config.sourceConfigured" :loading="saving" @click="submit">保存配置</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.table-link { display: flex; flex-wrap: wrap; gap: 8px; width: 100%; }
.table-link .el-input { flex: 1 1 170px; }
</style>
