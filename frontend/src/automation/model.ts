import { validateTarget, validateVariables, type ApiCase, type CaseResult, type Target } from './runner.ts'

export type Named = { id: string; name: string }
export type Scope = { departmentId: string; businessLineId: string }
export type BusinessLine = Named & { departmentId: string; revision: number }
export type ServiceConfig = { baseUrl?: string | null; variables: Record<string, string> }
export type EnvironmentDraft = Scope & Target & { name: string; variables: Record<string, string> }
export type Environment = EnvironmentDraft & {
  id: string; revision: number; canDelete: boolean; serviceConfigs: Record<string, ServiceConfig>
}
export type Catalog = { businessLines: BusinessLine[]; environments: Environment[] }
export type Service = Named & { revision: number; caseCount?: number; sceneCount?: number }
export type Stage = 'DRAFT' | 'IN_REVIEW' | 'REJECTED' | 'APPROVED' | 'PUBLISHED'
export type CaseTemplate = Omit<ApiCase, 'name'>
export type ReviewEvent = { actorId: string; actor: string; action: string; comment: string; at: number; revision: number }
export type CaseVersion = {
  versionNo: number; serviceId: string; serviceName: string; stage: Stage
  authorId: string; author: string; template: CaseTemplate; reviewLog: ReviewEvent[]
  createdAt: number; updatedAt: number; publishedAt: number | null
}
export type CaseRow = Named & {
  revision: number; actions: string[]; parameterCount: number; activeVersion: CaseVersion | null; pendingVersion: CaseVersion | null
}
export type CaseDetail = CaseRow & { history: CaseVersion[]; scenes: Named[] }
export type SceneDraft = Scope & { name: string; caseIds: string[] }
export type VersionRef = { caseId: string; versionNo: number }
export type SceneCase = VersionRef & ApiCase & { serviceId: string; serviceName: string }
export type SceneRow = Named & Scope & {
  revision: number; involvedServices: string[]; caseCount: number; canDelete: boolean
  cases: (VersionRef & { name: string })[]
}
export type Scene = Omit<SceneRow, 'cases'> & {
  cases: SceneCase[]; environments: Environment[]
}
export type RunState = 'RUNNING' | 'COMPLETED' | 'STOPPED' | 'INTERRUPTED'
export type RunResult = 'PASSED' | 'PARTIAL' | 'FAILED'
export type ReportRow = Scope & {
  id: string; executionNo: string; sceneId: string; sceneRevision: number; name: string
  departmentName: string; businessLineName: string; environmentId: string; environmentName: string
  environmentRevision: number; actorId: string; executor: string; startedAt: number; finishedAt: number | null
  state: RunState; result: RunResult | null; successRate: number | null; involvedServices: string[]
  passedCount: number | null; caseCount: number
}
export type Report = ReportRow & { results: CaseResult[] }
export type Page<T> = { items: T[]; total: number; page?: number; pageSize?: number }
export type ReportPage = Page<ReportRow> & {
  counts: Record<RunResult | 'ALL', number>; actors: Named[]; environments: Named[]
}
export type Execution = { id: string; executionNo: string; versions: VersionRef[]; replayed: boolean; startedAt: number; state: RunState }

export function variablesFromRows(rows: { key: string; value: string }[]): Record<string, string> {
  const values: Record<string, string> = Object.create(null)
  for (const { key, value } of rows) {
    const name = key.trim()
    if (Object.hasOwn(values, name)) throw new Error('参数名重复，请检查 ' + name)
    values[name] = value
  }
  validateVariables(values)
  return values
}

export function scopeOf({ departmentId, businessLineId }: Scope): Scope {
  if (!departmentId || !businessLineId) throw new Error('请选择部门和业务线')
  return { departmentId, businessLineId }
}

export function environmentDraft(draft: EnvironmentDraft) {
  scopeOf(draft)
  const { name, baseUrl, timeoutMs, variables } = draft
  const target = { baseUrl: baseUrl.trim(), timeoutMs }
  if (!name.trim() || name.trim().length > 40) throw new Error('环境名称应为 1 至 40 个字符')
  validateTarget(target)
  validateVariables(variables)
  return { name: name.trim(), ...target, variables: { ...variables } }
}

export function sceneDraft(draft: SceneDraft) {
  scopeOf(draft)
  const name = draft.name.trim()
  if (!name || name.length > 80) throw new Error('场景名称应为 1 至 80 个字符')
  const ids = draft.caseIds
  if (ids.length < 1 || ids.length > 30 || ids.some(id => !id)) throw new Error('请选择 1 至 30 条生效用例')
  if (new Set(ids).size !== ids.length) throw new Error('一个场景不能重复引用同一条用例')
  return { name, caseIds: ids.slice() }
}

export const resultLabel = { PASSED: '通过', PARTIAL: '部分通过', FAILED: '失败' }
export const stateLabel = { RUNNING: '执行中', COMPLETED: '已完成', STOPPED: '已停止', INTERRUPTED: '已中断' }
export function displayTime(ms: number | null) {
  return ms == null ? '—' : new Date(ms + 8 * 3600000).toISOString().slice(0, 19).replace('T', ' ')
}
