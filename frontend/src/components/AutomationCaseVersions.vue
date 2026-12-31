<script setup lang="ts">
import { ref } from 'vue'
import { time } from '../api/client'
import type { CaseDetail, CaseVersion, Catalog, Scope } from '../automation/model'
import { changeVersion, confirmDiscard, stageTitles, useScopeLabel, type CaseAction, type Decision } from '../automation/cases'
import { message } from '../automation/useAutomation'
import { ElMessage } from '../ui'

const props = defineProps<{ scope: Scope; catalog: Catalog; row: CaseDetail; action: CaseAction | 'history' }>()
const emit = defineEmits<{ close: []; saved: [] }>()
const label = useScopeLabel(props)
const history = props.action === 'history'
const titles = { history: '版本记录', submit: '提交评审', review: '评审用例', publish: '发布用例' }
const events: Record<string, string> = {
  CREATED: '创建草稿', UPDATED: '保存草稿', SUBMITTED: '提交评审',
  APPROVED: '评审通过', REJECTED: '已驳回', PUBLISHED: '已发布并生效',
}
const hint = {
  history: '已发布版本只读，场景执行时只使用当前生效版本。',
  submit: '提交后该版本将锁定，需由同部门其他成员评审。',
  review: '通过后由作者确认发布。驳回时请填写需要修改的内容。',
  publish: '发布后，引用此用例的场景在下次执行时将自动使用新版本，已开始的执行和历史报告不变。',
}
const active = props.row.activeVersion
const pending = props.row.pendingVersion
const versions = (history ? [pending, active, ...props.row.history] : [active, pending])
  .filter((item): item is CaseVersion => !!item)
const comment = ref(''), error = ref('')
const saving = ref(false)
function caption(version: CaseVersion) {
  if (version.stage !== 'PUBLISHED') return stageTitles[version.stage]
  return version.versionNo === active?.versionNo ? '生效中' : '历史版本'
}
async function close() {
  if (!saving.value && await confirmDiscard(!!comment.value.trim())) emit('close')
}
async function submit(decision?: Decision) {
  if (saving.value || props.action === 'history') return
  saving.value = true
  error.value = ''
  try {
    await changeVersion(props.scope, props.row, props.action, decision, comment.value)
    const result = decision === 'REJECT' ? '已驳回' : props.action === 'submit' ? '已提交评审'
      : props.action === 'review' ? '已通过评审，等待作者发布' : '已发布并生效'
    ElMessage.success('V' + pending?.versionNo + ' ' + result)
    emit('saved')
  } catch (cause) { error.value = message(cause) }
  finally { saving.value = false }
}
</script>

<template>
  <el-dialog :model-value="true" :title="titles[action]" width="min(820px, 96vw)" :show-close="!saving"
    :close-on-click-modal="false" :close-on-press-escape="!saving" :before-close="close">
    <h2>{{ row.name }}</h2>
    <p class="field-help">{{ label }}</p>
    <div class="comparison" :class="{ paired: !history && versions.length === 2 }">
      <details v-for="version in versions" :key="version.versionNo" :open="!history || caption(version) !== '历史版本'">
        <summary>
          <strong>V{{ version.versionNo }}</strong>
          <el-tag size="small" :type="version === active ? 'success' : version.stage === 'REJECTED' ? 'danger' : 'info'">
            {{ caption(version) }}
          </el-tag>
          {{ version.serviceName }} · 作者 {{ version.author }}
        </summary>
        <div class="template">
          <code><b>{{ version.template.method }}</b> {{ version.template.path }}</code>
          <code v-if="version.template.body">{{ version.template.body }}</code>
          <p class="field-help">预期 HTTP {{ version.template.expectedStatus }}</p>
          <p v-if="Object.keys(version.template.defaults || {}).length" class="field-help">
            用例默认值
            <code v-for="(value, key) in version.template.defaults" :key="key">{{ key }} = {{ value }}</code>
          </p>
          <p v-if="version.publishedAt" class="field-help">发布时间　{{ time(version.publishedAt) }}</p>
        </div>
        <ol class="log">
          <li v-for="event in version.reviewLog" :key="event.revision">
            <span>{{ time(event.at) }}</span> · {{ event.actor }} {{ events[event.action] || event.action }}
            <p v-if="event.comment">{{ event.comment }}</p>
          </li>
        </ol>
      </details>
    </div>
    <p v-if="action === 'publish'" class="affected">
      影响 {{ row.scenes.length }} 个场景
      <span v-for="item in row.scenes" :key="item.id">{{ item.name }}</span>
    </p>
    <p class="info">{{ hint[action] }}</p>
    <el-form v-if="action === 'review'" label-position="top" @submit.prevent>
      <el-form-item label="评审意见">
        <el-input v-model="comment" type="textarea" :rows="3" maxlength="500" placeholder="驳回时必填" :disabled="saving" />
      </el-form-item>
    </el-form>
    <template #footer>
      <p v-if="error" role="alert">{{ error }}</p>
      <el-button :disabled="saving" @click="close">{{ history ? '关闭' : '取消' }}</el-button>
      <template v-if="action === 'review'">
        <el-button type="danger" :disabled="saving" @click="submit('REJECT')">驳回</el-button>
        <el-button type="primary" :loading="saving" @click="submit('APPROVE')">评审通过</el-button>
      </template>
      <el-button v-else-if="!history" type="primary" :loading="saving" @click="submit()">
        {{ action === 'submit' ? '确认提交' : '确认发布' }}
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.comparison { display: grid; gap: 12px; margin: 16px 0; }
.paired { grid-template-columns: repeat(2, minmax(0, 1fr)); }
details { border: 1px solid #dfe7f1; border-radius: 9px; padding: 12px; min-width: 0; }
summary { cursor: pointer; }
summary .el-tag { margin-inline: 6px; }
summary, h2, code, .log, p { overflow-wrap: anywhere; }
.template { background: #f6f9fd; padding: 12px; margin-top: 12px; border-radius: 8px; }
code { display: block; font: 12px/1.6 ui-monospace, monospace; color: #2c4368; white-space: pre-wrap; }
.log { list-style: none; margin: 8px 0 0; padding: 0; color: #526789; font-size: 13px; line-height: 1.8; }
.log p { margin: 0 0 4px; color: #253a55; white-space: pre-wrap; }
.affected span { margin: 0 8px; color: #3159c5; }
.info { margin: 10px 0 0; padding: 10px 14px; background: #eef4ff; color: #405c8d; border-radius: 8px; font-size: 13px; line-height: 1.6; }
.el-form { margin-top: 14px; }
.el-form-item { margin-bottom: 0; }
[role=alert] { margin: 0 0 12px; color: #b5342e; text-align: left; }
@media (max-width: 620px) { .paired { grid-template-columns: minmax(0, 1fr); } }
</style>
