export type Row = Record<string, any>
export interface List<T = Row> { items: T[], total: number, nextCursor?: string }
export interface Agent extends Row {
  id: string
  departmentId: string
  agentKey: string
  name: string
  versionNo?: string
  versionRevisionId?: string
  revision: number
  ownerName: string
  accessMode: string
  responseMode?: string
  configured: boolean
}
export interface Revision extends Row {
  id: string
  kind: string
  agentId: string | null
  assetKey: string
  title: string
  versionNo: number
  stage: string
  revision: number
  contentHash: string
  creatorName: string
  createdBy: string
  body: Row
}
export interface DictEntry {
  id: string
  type: string
  code: string
  label: string
  sortOrder: number
  enabled: boolean
  revision: number
}
export const dictTypes = ['执行方式', '测试身份', '评测维度']
export const accessModes: Record<string, string> = { http: 'HTTP API', page: '页面交互', import: '导入已有记录' }
export const batchStates: Record<string, string> = {
  frozen: '已冻结', queued: '排队中', running: '执行中', paused: '已暂停', completed: '已完成',
  error: '执行异常', cancelled: '已取消', waiting: '待交互',
}
export const versionFormat = /^[A-Za-z0-9][A-Za-z0-9._+-]{0,63}$/
export function stageLabel(stage: string) {
  return ({ draft: '草稿', review: '评审中', approved: '待发布', published: '已生效', archived: '历史版本', retired: '已停用' } as Record<string, string>)[stage] || stage
}
export function selectedAgent(agents: Agent[], departmentId: string, preferred: string | null) {
  const visible = agents.filter(a => a.departmentId === departmentId)
  return visible.find(a => a.id === preferred) || visible[0]
}
export function dimensionLabel(code: string, entries: DictEntry[], revision?: Revision) {
  const snapshot = revision?.dimensionLabels ?? revision?.history?.find((h: Row) => h.action === 'publish')?.detail?.dimensions
  const label = snapshot?.[code]
  if (typeof label === 'string' && label.trim()) return label
  return entries.find(item => item.code === code)?.label || '维度待核对'
}
export function registration(data: Row, allowed: string[]) {
  const { departmentId, accessMode, responseMode } = data
  if (!departmentId || !allowed.includes(departmentId)) throw new Error('请选择有权限的所属部门')
  const name = data.name.trim(), agentKey = data.agentKey.trim(), versionNo = data.versionNo.trim()
  if (!name || name.length > 120) throw new Error('智能体名称须为 1～120 个字符')
  if (!/^[a-z][a-z0-9-]{1,79}$/.test(agentKey)) throw new Error('标识需以小写字母开头，仅含小写字母、数字和短横线，长度 2～80 位')
  if (versionNo && !versionFormat.test(versionNo)) throw new Error('请检查版本号格式')
  if (!Object.hasOwn(accessModes, accessMode)) throw new Error('请选择接入方式')
  return { departmentId, name, agentKey,
    ...(versionNo ? { versionNo } : {}), accessMode,
    ...(accessMode === 'http' && responseMode ? { responseMode } : {}),
  }
}
export function dictionaryChanges(entry: DictEntry, siblings: DictEntry[]) {
  const { type, sortOrder, revision, enabled } = entry
  const label = entry.label.trim()
  if (type !== '执行方式' && type !== '评测维度') throw new Error('该字典不允许修改')
  if (!label || label.length > 40 || (type === '评测维度' && /^D[0-9]+$/i.test(label))) throw new Error('请输入 1～40 个字符的显示名称')
  if (siblings.some(row => row.id !== entry.id && row.type === type && row.label.toLowerCase() === label.toLowerCase()))
    throw new Error('该类型下名称已存在')
  if (!Number.isInteger(sortOrder) || sortOrder < 0 || sortOrder > 999) throw new Error('排序值应为 0～999 的整数')
  return { label, sortOrder, revision, ...(type === '执行方式' ? { enabled } : {}) }
}
export function splitList(text: string) {
  return [...new Set(text.split(/[\n,，、]/).map(t => t.trim()).filter(Boolean))]
}
