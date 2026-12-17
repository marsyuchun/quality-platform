import { api } from '../api/client'
import {
  environmentDraft, sceneDraft, scopeOf, type BusinessLine, type Environment, type EnvironmentDraft,
  type Execution, type Report, type Scene, type SceneDraft, type SceneRow, type Scope, type ServiceConfig,
} from './model'
import { startPayload, type ExecutionPlan, type Observation } from './runner'

const base = '/automation'
const json = { 'Content-Type': 'application/json' }

async function save<T>(path: string, changes: object, params: object, current?: { id: string; revision: number }) {
  // Serialize before Axios merges options to keep user-defined variable names intact.
  const data = JSON.stringify(current ? { ...changes, revision: current.revision } : changes)
  return (await api.request<T>({
    method: current ? 'PUT' : 'POST', url: base + path + (current ? '/' + current.id : ''),
    data, headers: json, params,
  })).data
}

export function saveBusinessLine(departmentId: string, name: string, current?: BusinessLine) {
  if (!departmentId || (current && current.departmentId !== departmentId)) throw new Error('请选择所属部门')
  return save<BusinessLine>('/business-lines', current ? { name: name.trim() } : { departmentId, name: name.trim() },
    { departmentId }, current)
}

export function saveEnvironment(draft: EnvironmentDraft, current?: Environment) {
  return save<Environment>('/environments', environmentDraft(draft), scopeOf(draft), current)
}
export async function removeEnvironment(env: Environment) {
  await api.delete(base + '/environments/' + env.id, { params: scopeOf(env), data: { revision: env.revision } })
}
export async function saveServiceConfig(scope: Scope, env: Environment, serviceId: string, config: ServiceConfig) {
  const payload = { revision: env.revision, baseUrl: config.baseUrl?.trim() || '', variables: config.variables }
  return (await api.put<Environment>(base + '/environments/' + env.id + '/services/' + serviceId,
    JSON.stringify(payload), { params: scopeOf(scope), headers: json })).data
}

export function saveScene(draft: SceneDraft, current?: Scene) {
  return save<Scene>('/scenes', sceneDraft(draft), scopeOf(draft), current)
}
export async function removeScene(scene: SceneRow) {
  await api.delete(base + '/scenes/' + scene.id, { params: scopeOf(scene), data: { revision: scene.revision } })
}
export async function loadScene(scope: Scope, id: string, signal?: AbortSignal) {
  return (await api.get<Scene>(base + '/scenes/' + id, { params: scopeOf(scope), signal })).data
}
export async function loadReport(scope: Scope, id: string, signal?: AbortSignal) {
  return (await api.get<Report>(base + '/reports/' + id, { params: scopeOf(scope), signal })).data
}
export async function startExecution(scope: Scope, plan: ExecutionPlan, requestId: string) {
  return (await api.post<Execution>(base + '/scenes/' + plan.sceneId + '/executions',
    startPayload(plan, requestId), { params: scopeOf(scope) })).data
}
export async function finishExecution(scope: Scope, id: string, results: Observation[] | null) {
  const data = results ? { state: 'COMPLETED', results } : { state: 'STOPPED' }
  return (await api.put<Report>(base + '/executions/' + id + '/result', data, { params: scopeOf(scope) })).data
}
