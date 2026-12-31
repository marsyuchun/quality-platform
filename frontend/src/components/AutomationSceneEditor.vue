<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { ElMessage } from '../ui'
import type { CaseRow, Page, Scene, Scope } from '../automation/model'
import { loadScene, saveScene } from '../automation/workspace'
import { message, useAutomation } from '../automation/useAutomation'

const props = defineProps<{ scope: Scope; id?: string }>()
const emit = defineEmits<{ saved: []; close: [] }>()
type Step = { caseId: string; name: string; serviceName: string; serviceId: string; versionNo: number }
const scene = shallowRef<Scene>()
const name = ref('')
const steps = ref<Step[]>([])
const error = ref('')
const q = ref('')
const page = ref(1)
const saving = ref(false)
const pending = ref(!!props.id)
const cancel = new AbortController()
const { data, load, loading, error: listError } = useAutomation<Page<CaseRow>>('cases', { items: [], total: 0 },
  () => ({ ...props.scope, q: q.value.trim() || undefined, effectiveOnly: true, page: page.value, pageSize: 10 }))
const services = computed(() => [...new Map(steps.value.map(step => [step.serviceId, step.serviceName])).values()])
const dirty = computed(() => name.value !== (scene.value?.name || '') ||
  steps.value.map(s => s.caseId).join() !== (scene.value?.cases || []).map(s => s.caseId).join())
function close() {
  if (!saving.value && (!dirty.value || window.confirm('放弃未保存的场景修改？'))) emit('close')
}
onBeforeUnmount(() => cancel.abort())
onMounted(async () => {
  void load()
  if (!props.id) return
  try {
    const s = await loadScene(props.scope, props.id, cancel.signal)
    scene.value = s
    name.value = s.name
    steps.value = s.cases.slice()
  } catch (cause) { error.value = message(cause) }
  finally { pending.value = false }
})
function add(row: CaseRow) {
  const v = row.activeVersion
  if (!v || steps.value.some(s => s.caseId === row.id) || steps.value.length >= 30) return
  steps.value.push({ name: row.name, caseId: row.id, serviceId: v.serviceId, serviceName: v.serviceName, versionNo: v.versionNo })
}
function move(index: number, delta: number) {
  const [step] = steps.value.splice(index, 1)
  if (delta) steps.value.splice(index + delta, 0, step)
}
async function save() {
  if (saving.value || (props.id && !scene.value)) return
  saving.value = true
  try {
    await saveScene({ ...props.scope, name: name.value, caseIds: steps.value.map(s => s.caseId) }, scene.value)
    if (cancel.signal.aborted) return
    ElMessage.success('场景已保存')
    emit('saved')
  } catch (cause) { error.value = message(cause) }
  finally { saving.value = false }
}
</script>

<template>
  <el-dialog :model-value="true" :title="id ? '编辑场景' : '新增场景'" width="min(880px, 94vw)"
    :before-close="close" :close-on-click-modal="false" top="6vh">
    <div v-loading="pending" class="scene-editor">
      <label>场景名称<el-input v-model="name" maxlength="80" placeholder="例如，订单查询回归" /></label>
      <div class="columns">
        <section>
          <h3>选择已生效用例</h3>
          <el-input v-model="q" clearable aria-label="搜索用例" placeholder="搜索用例名称或路径"
            @input="page = 1; load()" />
          <div class="scroll" v-loading="loading">
            <div v-for="c in data.items" :key="c.id" class="step">
              <span>{{ c.name }}<small>{{ c.activeVersion?.serviceName }} · V{{ c.activeVersion?.versionNo }}</small></span>
              <el-button link type="primary" @click="add(c)" :disabled="steps.length >= 30 || steps.some(s => s.caseId === c.id)">添加</el-button>
            </div>
            <p v-if="!data.items.length && !loading">暂无可选用例，请先在用例维护中发布。</p>
          </div>
          <el-pagination v-model:current-page="page" layout="prev,pager,next" size="small" :pager-count="5"
            hide-on-single-page :total="data.total" :page-size="10" @current-change="load" />
        </section>
        <section>
          <h3>执行顺序 · {{ steps.length }} / 30</h3>
          <p class="muted">涉及服务　{{ services.join('、') || '尚未选择' }}</p>
          <div class="scroll">
            <div v-for="(s,i) in steps" :key="s.caseId" class="step">
              <span>{{ i + 1 }}. {{ s.name }}<small>{{ s.serviceName }} · V{{ s.versionNo }}</small></span>
              <div>
                <el-button link type="primary" :disabled="!i" @click="move(i,-1)">上移</el-button>
                <el-button link type="primary" :disabled="i === steps.length-1" @click="move(i,1)">下移</el-button>
                <el-button link type="danger" @click="move(i,0)">移除</el-button>
              </div>
            </div>
          </div>
          <p class="muted">按顺序执行，每次启动只使用当时的生效版本。</p>
        </section>
      </div>
      <el-alert v-if="error || listError" type="error" :title="error || listError" :closable="false" />
    </div>
    <template #footer>
      <el-button :disabled="saving" @click="close">取消</el-button>
      <el-button type="primary" :loading="saving" :disabled="pending || (!!id && !scene)" @click="save">保存场景</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.scene-editor { max-height:65vh; overflow:auto }
.columns { display:grid; grid-template-columns:1fr 1.25fr; gap:14px; margin:15px 0 }
.columns section { border:1px solid #dce5f0; border-radius:10px; padding:14px; min-width:0; overflow-wrap:anywhere }
.columns h3 { margin:0 0 12px }
.scroll { max-height:36vh; overflow:auto }
.step { padding:10px 0; border-bottom:1px solid #edf1f5; display:flex; align-items:center; justify-content:space-between; gap:8px; flex-wrap:wrap }
.step small { display:block; color:#64758a }
@media(max-width:720px){.columns{grid-template-columns:minmax(0,1fr)}}
</style>
