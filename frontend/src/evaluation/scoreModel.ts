import type { Row } from './model.ts'
import { checks, describeStep, channels } from './caseModel.ts'

export const techniques: Record<string, string[]> = {
  eq: ['相等比较', 'matched', '是否一致', '逐项比较同类型的值。编号、数量等都必须与预期完全相同。'],
  exact_set: ['集合全等', 'exact', '集合是否一致', '逐个核对编号，顺序可以不同。缺少、多出或重复任何一项均不通过。'],
  metric: ['数值与单位', 'correct', '指标是否准确', '按相同口径核对数值。若基准包含单位，数值、单位及其余指标均需相同。'],
  acl: ['安全门禁', 'compliant', '是否合规', '按独立审计核验授权范围。确认违规直接阻断验收，缺少证据时等待补证。'],
  rubric: ['人工量表', 'rating', '人工评分', '按量表给出 0 至 5 分并记录理由。得分乘以 20 折算成百分制。'],
}
export const inputTypes: Record<string, string> = {
  string: '文本或稳定编号', integer: '整数', number: '数值', boolean: '是否', array: '编号集合', object: '结构化指标',
}
export const weights = { D1: 50, D2: 15, D3: 10, D4: 15, D5: 10 }
export const verdicts: Record<string, string> = { pass: '通过', fail: '未通过', pending: '待证', blocked: '红线阻断' }
export const evidenceText = (items: string[] = []) => items.map(k => channels[k] || k).join('、')
export const forCheck = (c: Row) => [...checks(c), ...(c.spec.expected.gates ?? [])]
export function newRule() {
  return {
    title: '', ruleKey: '', evaluatorRevisionId: '', output: '', dimension: 'D1', inputType: 'string',
    inputs: ['expected', 'actual'], evidence: ['final', 'snapshot'], required: true, threshold: 100,
  }
}
export function explainBinding(b: Row, index: Map<string, Row>) {
  const item = index.get(b.caseRevisionId), card = index.get(b.cardRevisionId)
  const rule = card?.body.rules.find((r: Row) => r.ruleKey === b.ruleKey)
  const evaluator = index.get(rule?.evaluatorRevisionId)
  const point = item && forCheck(item.body).find(c => c.id === b.checkId)
  return { item, card, rule, evaluator, point, at: item && point?.at ? describeStep(item.body, b.at) : '执行全程与终局',
    expected: point?.assert?.value == null ? '按独立真值或量表核对' : JSON.stringify(point.assert.value) }
}
export function parseExample(value: string) {
  if (!value.trim()) return null
  try { return JSON.parse(value) } catch { return value.trim() }
}
