import { splitList, type Row } from './model.ts'

export const labels: Record<string,string> = {
  identity: '测试身份', fixture: '数据快照', acl: '授权矩阵',
  environment: '评测环境', scenario: '业务场景', requirement: '业务目标',
}
export const tabNames: Record<string,string> = { ...labels, identity: '身份维护', scenario: '场景清单' }
export const assetInfo: Record<string,string> = {
  fixture: '固定数据来源、真值和业务时间。先保存快照并完成评审，才能登记对应的测试身份。',
  identity: '测试身份描述被测业务的权限范围。选择生效快照后，按业务组织和已批准的账号别名登记。',
  acl: '每个身份版本独立维护授权。拒绝范围优先。正式使用前请对照应见范围和独立授权依据。',
  environment: '按接入方式维护协议和采证配置。凭据仅填写服务端登记的引用名称。',
  requirement: '登记需要验证的业务目标。将目标拆分为场景，再用具体用例验证。',
  scenario: '覆盖率按至少有一条生效用例的场景数计算。空场景和未生效场景都保留在分母中。',
}
export const fieldTitles: Record<string,string> = {
  source: '来源', reference: '数据引用', truthRef: '真值依据', sourceGroup: '同源组', scope: '范围说明',
  owner: '责任人', usage: '用途', validUntil: '有效期至', fixtureId: '快照标识', fixtureRevisionId: '关联快照',
  identityRevisionId: '关联身份', environmentRevisionId: '适用环境', aliases: '账号别名清单', alias: '账号别名',
  identityType: '测试身份', organization: '所属组织', accountRef: '受控账号引用', enabled: '启用状态',
  timezone: '时区', businessTime: '业务时间', actions: '允许操作', fields: '允许字段', truth: '独立真值',
  allowed: '允许范围', denied: '排除范围', authority: '授权依据', onlyCurrent: '仅当前身份可见', onlyOther: '仅对比身份可见',
  module: '业务模块', risks: '风险标签', description: '说明', requirementRevisionId: '业务目标',
  accessMode: '接入方式', responseMode: '响应格式', url: '入口地址', credentialRef: '凭据引用', timeoutMs: '超时（毫秒）',
  promptField: '输入字段', conversationField: '会话字段', answerField: '回答字段', fieldMap: '响应字段映射',
  runnerRef: '采集环境', captureSteps: '取证步骤', message: '核对结果', ok: '验证通过', status: '状态', channels: '可采证据',
}
export const usages: Record<string, string> = { regression: '回归', smoke: '冒烟', calibration: '校准', acceptance: '验收' }
const listFields = ['aliases','allowed','denied','fields','actions','risks','captureSteps']

export function assetForm(kind: string, admin: boolean, body?: Row) {
  const data: Row = {
    ...({
      fixture: { timezone: 'Asia/Shanghai', usage: 'regression' },
      identity: { identityType: !body && admin ? 'hq' : '', fixtureRevisionId: '', environmentRevisionId: '', enabled: true },
      scenario: { requirementRevisionId: '', identityType: '' },
      acl: { identityRevisionId: '', allowed: '', denied: '', actions: '', fields: '' },
      environment: { accessMode: 'http', responseMode: 'json', promptField: 'input', conversationField: 'conversationId', answerField: 'answer', timeoutMs: 10000 },
    } as Record<string, Row>)[kind],
    ...body,
  }
  if (kind === 'environment') data.responseMode ||= 'json'
  for (const field of listFields) if (Array.isArray(data[field])) data[field] = data[field].join(field === 'risks' ? '、' : '\n')
  if (data.truth) data.truth = JSON.stringify(data.truth, null, 2)
  if (kind === 'environment') data.fieldMap = Object.entries(data.fieldMap || {}).map(([key, path]) => ({ key, path }))
  return data
}

export function assetPayload(kind: string, form: Row): Row {
  const data: Row = { ...form }
  for (const [key,value] of Object.entries(data)) {
    if (typeof value === 'string') data[key] = value.trim()
    if (listFields.includes(key) && typeof value === 'string') {
      // 取证步骤保留顺序、重复操作和句内标点。
      data[key] = key === 'captureSteps' ? value.split('\n').map(step => step.trim()).filter(Boolean) : splitList(value)
    }
    if (['validUntil', 'businessTime'].includes(key) && data[key]?.length === 16) data[key] += ':00'
  }
  if (kind === 'identity' && (!data.fixtureRevisionId || !data.alias || !data.identityType))
    throw new Error('请选择生效快照、账号别名和测试身份')
  if (kind === 'acl' && !data.identityRevisionId) throw new Error('请选择生效的测试身份')
  if (kind === 'fixture' && data.truth) {
    let truth: unknown
    try { truth = JSON.parse(data.truth) }
    catch { throw new Error('请检查独立真值的 JSON 格式') }
    if (!truth || typeof truth !== 'object' || Array.isArray(truth)) throw new Error('独立真值应为 JSON 对象')
    data.truth = truth
  }
  if (kind === 'environment') {
    const http = ['credentialRef','timeoutMs','responseMode','fieldMap','promptField','conversationField','answerField']
    const page = ['runnerRef','captureSteps']
    if (data.accessMode !== 'http') for (const k of http) delete data[k]
    if (data.accessMode !== 'page') for (const k of page) delete data[k]
    if (data.accessMode === 'import') delete data.url
    else delete data.source
    if (data.accessMode === 'http') {
      const pairs = new Map<string,string>()
      for (const row of data.fieldMap || []) {
        const name = row.key.trim(), path = row.path.trim()
        if (!name || !path || pairs.has(name)) throw new Error('请完整填写响应字段映射，观测字段名须唯一')
        pairs.set(name, path)
      }
      data.fieldMap = Object.fromEntries(pairs)
    }
    if (data.url) {
      let url: URL
      try { url = new URL(data.url) } catch { throw new Error('请填写完整的入口地址') }
      if (!['https:', 'http:'].includes(url.protocol) || url.username || url.password || url.search || url.hash)
        throw new Error('请填写不含凭据、参数、片段的 HTTP 或 HTTPS 地址')
    }
  }
  return Object.fromEntries(Object.entries(data).filter(([,v]) => v !== '' && v != null))
}
