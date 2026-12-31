<script setup lang="ts">
import { onMounted, ref } from 'vue'
import type { Page, SceneRow, Scope } from '../automation/model'
import { message, useAutomation } from '../automation/useAutomation'
import { removeScene } from '../automation/workspace'
import AutomationSceneEditor from './AutomationSceneEditor.vue'
import { ElMessage } from '../ui'

const props = defineProps<{ scope: Scope }>()
const emit = defineEmits<{ run: [id: string] }>()
const editing = defineModel<{ id?: string }>('editing')
const sceneName = ref('')
const serviceName = ref('')
const query = ref({})
const page = ref(1)
const { data, loading, error, load } = useAutomation<Page<SceneRow>>('scenes', { items: [], total: 0 },
  () => ({ ...props.scope, ...query.value, page: page.value, pageSize: 20 }))
onMounted(load)
function search(reset = false) {
  if (reset) sceneName.value = serviceName.value = ''
  query.value = { sceneName: sceneName.value.trim() || undefined, serviceName: serviceName.value.trim() || undefined }
  page.value = 1
  void load()
}
const deleting = ref(false)
async function discard(row: SceneRow) {
  if (deleting.value || !window.confirm(`确定删除场景“${row.name}”？历史记录会保留。`)) return
  deleting.value = true
  try {
    await removeScene(row)
    if (data.value.items.length === 1 && page.value > 1) page.value--
    await load()
  } catch (cause) { ElMessage.error(message(cause)) }
  finally { deleting.value = false }
}
</script>

<template>
  <section class="table-panel">
    <div class="panel-title"><h2>场景列表 <small class="muted">{{ data.total }}</small></h2></div>
    <form class="scene-search" role="search" @submit.prevent="search()">
      <label>场景名称<el-input v-model="sceneName" aria-label="场景名称" maxlength="80" clearable placeholder="请输入场景名称" /></label>
      <label>服务名称<el-input v-model="serviceName" aria-label="服务名称" maxlength="60" clearable placeholder="请输入涉及的服务名称" /></label>
      <el-button type="primary" native-type="submit">搜索</el-button>
      <el-button @click="search(true)">重置</el-button>
    </form>
    <el-alert v-if="error" type="error" :closable="false" :title="error" />
    <div v-loading="loading" class="scene-table">
      <div class="scene-row labels"><span>场景名称</span><span>涉及服务</span><span>用例数量</span><span>执行顺序与生效版本</span><span>操作</span></div>
      <div class="scene-row" v-for="row in data.items" :key="row.id">
        <strong>{{ row.name }}</strong>
        <span><small>涉及服务</small>{{ row.involvedServices.join('、') }}</span>
        <span><small>用例数量</small>{{ row.caseCount }}</span>
        <ol><li v-for="c in row.cases" :key="c.caseId">{{ c.name }} <span class="muted">V{{ c.versionNo }}</span></li></ol>
        <div>
          <el-button link type="primary" @click="emit('run', row.id)">执行</el-button>
          <el-button link type="primary" @click="editing = { id: row.id }">编辑</el-button>
          <el-button v-if="row.canDelete" link type="danger" :disabled="deleting" @click="discard(row)">删除</el-button>
        </div>
      </div>
      <el-empty v-if="!data.items.length && !loading" description="没有匹配的场景，请更改条件或新增场景" />
    </div>
    <el-pagination class="pagination" v-model:current-page="page" :total="data.total" :page-size="20" layout="prev,pager,next" hide-on-single-page @current-change="load" />
    <AutomationSceneEditor v-if="editing" :scope="scope" :id="editing.id" @close="editing = undefined"
      @saved="editing = undefined; search(true)" />
  </section>
</template>

<style scoped>
.scene-search { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)) auto auto; padding:0 18px 18px; gap:10px }
.scene-search label { display:flex; gap:8px; align-items:center; white-space:nowrap; font-size:13px; min-width:0 }
.scene-search .el-button {margin:0}
.scene-row { display:grid; grid-template-columns:1.2fr 1fr .55fr 1.65fr minmax(150px,.8fr); align-items:center; gap:14px; padding:16px 18px; border-top:1px solid #edf1f5; font-size:13px; line-height:1.8; overflow-wrap:anywhere }
.scene-row:hover { background:#f9fbff }
.scene-row ol { margin:0; padding-left:1.5em; max-height:150px; overflow:auto }
.scene-row small { display:none }
.labels { color:#5b718c; background:#f6f9fd; padding-block:10px; font-size:12px }
@media(max-width:940px) {
  .scene-search { grid-template-columns:1fr 1fr }
  .scene-search label, .scene-row > :is(strong,ol,div) { grid-column:1/-1 }
  .scene-row { grid-template-columns:1fr 1fr; gap:6px }
  .scene-row small {display:block; color:#64758d}
  .labels {display:none}
}
</style>
