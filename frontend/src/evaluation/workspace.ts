import { isAxiosError, isCancel } from 'axios'
import { inject, onScopeDispose, provide, reactive, type InjectionKey } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { explain } from '../api/client'
import { useAuth } from '../stores/auth'
import { ElMessage } from '../ui'
import { dimensionLabel, type Agent, type DictEntry, type Revision } from './model'
import { evaluationClient } from './client'
export * from './model'
export * from './client'

export function errorText(error: unknown): string {
  if (isAxiosError(error)) {
    const field = error.response?.data?.field_path
    return (field ? field + ' · ' : '') + explain(error)
  }
  return error instanceof Error ? error.message : '操作失败，请重试'
}

export async function run<T>(work: () => Promise<T>, success?: string): Promise<T | undefined> {
  try {
    const value = await work()
    if (success) ElMessage.success(success)
    return value
  } catch (error) {
    if (!isCancel(error)) ElMessage.error(errorText(error))
    return undefined
  }
}

function workspace(agent: Agent, dictionaries: Record<string, DictEntry[]>) {
  const auth = useAuth(), route = useRoute(), router = useRouter()
  const { id: agentId, departmentId } = agent
  const controller = new AbortController()
  onScopeDispose(() => controller.abort())
  const client = evaluationClient(departmentId, controller.signal, { agentId })
  function dict(type: string) { return dictionaries[type] || [] }
  function go(name: string, query: Record<string, string> = {}) {
    const path = name === 'home' ? '/agent' : '/agent/' + (name === 'agent' ? 'agents' : name)
    return router.push({ path, query })
  }
  return reactive({
    ...client, agent, agentId, departmentId, userId: String(auth.user?.id), admin: !!auth.user?.adminFlag,
    page: route.path.split('/')[2] || 'home', run, dict, go,
    dimension(code: string, revision?: Revision) { return dimensionLabel(code, dict('评测维度'), revision) },
    assets(kind: string) { return client.all<Revision>(kind === 'case' ? '/cases' : '/assets/' + kind, { agentId }) },
  })
}
const key: InjectionKey<ReturnType<typeof workspace>> = Symbol('agent-evaluation')
export function provideEvaluation(agent: Agent, dictionaries: Record<string, DictEntry[]>) {
  const context = workspace(agent, dictionaries)
  provide(key, context)
  return context
}
export function useEvaluation() {
  const context = inject(key)
  if (!context) throw new Error('未选择评测对象')
  return context
}
