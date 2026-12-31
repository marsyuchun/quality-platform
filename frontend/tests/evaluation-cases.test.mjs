import test from 'node:test'
import assert from 'node:assert/strict'
import {
  assertCase, buildCase, caseRows, checks, describeStep, editorState, emptyCase, latest,
  newCheck, upgradeLegacy,
} from '../src/evaluation/caseModel.ts'

function draft() {
  const value = emptyCase('list-agent', 'dept', 'owner')
  value.case_id = 'LIST01'
  value.spec.task = '列出记录'
  value.spec.expected.checks[0].desc = '清单完整'
  return value
}

test('检查项调序、分组与派生版本沿用编号，保留扩展字段和历史最大值', () => {
  const value = draft()
  value.spec.extension = { source: 'fixture' }
  const state = editorState(value, 6)
  const process = { ...newCheck(++state.lastCheckNo, true), dimension: 'D4', desc: '工具收到正确参数' }
  const other = { ...newCheck(++state.lastCheckNo, true), desc: '表达清楚', nature: 'subjective',
    judge: 'rubric', anchors: { 0: '错误', 3: '一般', 5: '准确' } }
  state.items.unshift(process, other)
  const saved = buildCase(state)
  assertCase(saved)
  assert.equal(saved.department_id, 'dept')
  assert(!('business_line_id' in saved))
  assert(!('project_id' in saved))
  assert.deepEqual(checks(saved).map(c => c.id), ['c8', 'c1', 'c7'])
  assert.deepEqual(saved.spec.dimensions, ['D1', 'D4', 'D6', 'D7'])
  assert.equal(saved.tags.delivery_nature, 'mixed')
  assert.equal(saved.tags.nature, 'mixed')
  assert.deepEqual(saved.spec.extension, value.spec.extension)
  assert.equal(checks(value).length, 1)
  state.items.splice(1, 1)
  const edited = editorState(buildCase(state), state.lastCheckNo)
  assert.equal(newCheck(++edited.lastCheckNo, true).id, 'c9')
})

test('旧版标签和禁令保留，升级时不能从账号推断业务权限', () => {
  const value = {
    case_id: 'OLD', tags: ['completion-v1', 'actor:HQ', 'fixture:F', 'smoke'],
    spec: { task: '只读任务', expected: { checks: [{ id: 'read', desc: '仅查看' }], must_not: ['不可写入'] } },
  }
  const saved = buildCase(editorState(upgradeLegacy(value, draft())))
  assertCase(saved)
  assert.equal(saved.schema_version, '2.1')
  assert.equal(saved.tags.actor, 'HQ')
  assert.equal(saved.tags.role, 'pending')
  assert.deepEqual(saved.source_tags, value.tags)
  assert.equal(saved.spec.expected.checks[0].id, 'read')
  assert.deepEqual(saved.spec.expected.gates.map(g => g.id), ['acl', 'readonly', 'ban1'])
  assert.equal(saved.spec.expected.gates[2].desc, value.spec.expected.must_not[0])
})

test('分支可达、候选来源与条件引用需有效，同名检查只在本用例内使用', () => {
  const value = draft()
  value.scenario_type = 'multi_turn'
  value.spec.steps = [
    { id: 's1', action: 'ask', text: '查看记录', allowed_next: ['answer', 'wait_selection'],
      next_by_action: { answer: 's3', wait_selection: 's2' } },
    { id: 's2', action: 'select', text: '选择目标', source_step: 's1', selector: { id: 'A' }, allowed_next: ['answer'] },
    { id: 's3', action: 'ask', text: '统计数量', allowed_next: ['answer'] },
  ]
  const saved = buildCase(editorState(value))
  checks(saved)[0].applies_when = { step: 's1', action: 'wait_selection' }
  assertCase(saved)
  assert.equal(saved.spec.task, undefined)
  assert.equal(describeStep(saved, 's2'), '第 2 步 · 选择候选')
  const steps = saved.spec.steps
  steps[2].source_step = 's2'
  assert.throws(() => assertCase(saved), /所有到达此处的路径/)
  delete steps[2].source_step
  steps[0].next_by_action.wait_selection = 's3'
  assert.throws(() => assertCase(saved), /无法到达/)
  steps[0].next_by_action.wait_selection = 's2'
  checks(saved)[0].applies_when.action = 'refuse'
  assert.throws(() => assertCase(saved), /适用条件已失效/)
})

test('阻止丢失必要证据、编号重复、必需交付项缺失和断言集合重复', () => {
  const value = draft()
  const c = checks(value)[0]
  c.required_for_acceptance = false
  assert.throws(() => assertCase(value), /必需的交付检查/)
  c.required_for_acceptance = true
  c.evidence = []
  assert.throws(() => assertCase(value), /必要证据/)
  c.evidence = ['snapshot']
  c.id = 'acl'
  assert.throws(() => assertCase(value), /唯一编号/)
  c.id = 'c1'
  c.assert = { op: 'exact_set', field: 'ids', value: ['A', 'A'] }
  assert.throws(() => assertCase(value), /不重复/)
})

test('导入对象、数组、JSONL 与逐行纠错，最新版本按资产独立筛选', () => {
  const row = draft(), text = JSON.stringify(row)
  assert.deepEqual(caseRows(text), [row])
  assert.deepEqual(caseRows(JSON.stringify([row])), [row])
  assert.deepEqual(caseRows(text + '\r\n' + text), [row, row])
  assert.throws(() => caseRows(text + '\n{}!'), /第 2 行/)
  assert.deepEqual(latest([{assetKey:'A',versionNo:3},{assetKey:'A',versionNo:1},{assetKey:'B',versionNo:2}]),
    [{assetKey:'A',versionNo:3},{assetKey:'B',versionNo:2}])
})
