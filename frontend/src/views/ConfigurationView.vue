<script setup lang="ts">
import { onMounted, reactive, ref, watch } from 'vue'
import PageHeading from '../components/PageHeading.vue'
import { api, action, explain, time, type Row } from '../api/client'
const centralEndpoint = 'https://openapi-rdc.aliyuncs.com'
const form = reactive({ edition: 'CENTRAL', baseUrl: centralEndpoint, organizationId: '', token: '' })
const config = ref<Row>({}), loading = ref(false), busy = ref(false), verifying = ref(false), feedback = ref(''), error = ref('')
watch(() => form.edition, edition => { if (edition === 'CENTRAL') form.baseUrl = centralEndpoint; else if (form.baseUrl === centralEndpoint) form.baseUrl = '' })
async function load() { loading.value = true; await action(async () => { config.value = (await api.get('/source')).data; form.edition = config.value.edition; form.baseUrl = config.value.baseUrl; form.organizationId = config.value.organizationId }); loading.value = false }
async function save() {
  error.value = ''; feedback.value = ''
  if (!form.baseUrl.trim() || (form.edition === 'CENTRAL' && !form.organizationId.trim())) { error.value = '请填写服务接入点和中心版组织标识'; return }
  busy.value = true
  try { config.value = (await api.put('/source', form)).data; form.token = ''; feedback.value = '配置已保存，请测试连接后前往云效任务获取项目' } catch (e) { error.value = explain(e) } finally { busy.value = false }
}
async function verify() { verifying.value = true; error.value = ''; feedback.value = ''; try { const result = (await api.post('/source/verify', undefined, { timeout: 120000 })).data; feedback.value = result.message; config.value = (await api.get('/source')).data } catch (e) { error.value = explain(e) } finally { verifying.value = false } }
onMounted(load)
</script>
<template><PageHeading title="系统配置" section="系统管理" description="配置阿里云效的数据源与访问凭据" />
  <section class="table-panel" v-loading="loading"><div class="panel-title"><h2>阿里云效配置</h2><el-tag :type="config.verified ? 'success' : 'info'">{{ config.verified ? '连接已验证' : config.configured ? '待验证' : '尚未配置' }}</el-tag></div>
    <div class="configuration-body"><p class="form-intro">令牌由服务端加密保存；页面只显示配置状态。</p><el-alert v-if="feedback" :title="feedback" type="success" :closable="false" /><el-alert v-if="error" :title="error" type="error" :closable="false" />
      <el-form label-position="top" @submit.prevent="save"><el-form-item label="云效版本" required><el-select v-model="form.edition"><el-option label="中心版" value="CENTRAL" /><el-option label="Region 版" value="REGION" /></el-select></el-form-item>
        <el-form-item v-if="form.edition === 'CENTRAL'" label="组织标识（Organization ID）" required><el-input v-model="form.organizationId" placeholder="在云效组织管理后台的基本信息中获取" maxlength="128" /></el-form-item>
        <el-form-item label="服务接入点" required><el-input v-model="form.baseUrl" :placeholder="form.edition === 'CENTRAL' ? centralEndpoint : 'https://你的云效实例访问域名'" maxlength="512" /><p v-if="form.edition === 'CENTRAL'" class="field-help">中心版使用 {{ centralEndpoint }}，请勿填写 devops.aliyun.com 控制台地址。<el-button v-if="form.baseUrl !== centralEndpoint" link type="primary" @click="form.baseUrl = centralEndpoint">使用官方接入点</el-button><br>修正同一组织的接入点时，可留空沿用已保存的 Token。</p><p v-else class="field-help">Region 版填写实例访问域名，不附加接口路径。</p></el-form-item>
        <el-form-item label="Token（访问令牌）"><el-input v-model="form.token" type="password" show-password autocomplete="new-password" :placeholder="config.tokenConfigured ? '已配置；留空保留当前数据源的令牌' : '请输入具备项目与工作项只读权限的令牌'" maxlength="4096" /><p class="field-help">{{ config.tokenConfigured ? '当前数据源已有加密令牌，服务端不会回传原文。' : '需要项目、工作项、工作项类型及关联项的只读权限。' }}</p></el-form-item>
        <div class="form-actions"><el-button type="primary" native-type="submit" :loading="busy">保存配置</el-button><el-button :disabled="!config.configured" :loading="verifying" @click="verify">测试已保存的连接</el-button></div>
      </el-form><p v-if="config.verifiedAt" class="help-text">最近验证：{{ time(config.verifiedAt) }}</p>
    </div>
  </section><p class="page-footnote">切换组织或服务域名会使用独立项目目录；更新令牌后，下次需求同步将重新建立基线。</p>
</template>
