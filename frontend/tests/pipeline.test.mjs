import assert from 'node:assert/strict'
import test from 'node:test'
import {
  accept, addCheck, createPipeline, executionId, resolveCheck, sendBack, stages, start, submit,
} from '../src/pipeline.ts'

const create = () => createPipeline('P1', '版本验收', '交易', '1.0')
const tool = {
  title: '接口回归', kind: '外部工具', target: 'CI', criteria: '所有用例通过',
  required: true, trigger: '手动发起',
}

function pass(run, i) {
  const id = run.checks[run.current][i].kind === '人工检查' ? undefined : executionId(run, i)
  resolveCheck(run, i, true, '验收记录', id)
}

test('六阶段依次流转，必检、受理和结束归档不能跳过', () => {
  const run = create()
  assert.deepEqual(stages.map(s => s.name), ['产品阶段', '研发阶段', '测试阶段', '预发阶段', '上线阶段', '结束'])
  for (const [i, checks] of run.checks.entries()) {
    assert.equal(run.current, i)
    submit(run)
    assert.equal(run.handoff || run.closed, false)
    for (const j of checks.keys()) pass(run, j)
    submit(run)
    if (i < 5) {
      assert.equal(run.handoff, true)
      const locked = structuredClone(run)
      addCheck(run, i, tool)
      submit(run)
      assert.deepEqual(run, locked)
      accept(run)
    }
  }
  assert.equal(run.closed, true)
  const archived = structuredClone(run)
  sendBack(run, 0, '重做')
  addCheck(run, 5, tool)
  assert.deepEqual(run, archived)
})

test('退回和重试使旧回执失效，保留原证据与扩展规则', () => {
  const run = create()
  addCheck(run, 0, tool)
  const checks = run.checks[0]
  start(run, 3)
  assert.equal(checks[3].state, '待处理')
  pass(run, 0)
  pass(run, 1)
  pass(run, 2)
  start(run, 3)
  const old = executionId(run, 3)
  resolveCheck(run, 3, false, '回归异常', old)
  submit(run)
  assert.equal(run.handoff, false)
  start(run, 3)
  resolveCheck(run, 3, true, '过期', old)
  assert.equal(checks[3].state, '等待回执')
  pass(run, 3)
  submit(run)
  sendBack(run, 0, ' ')
  assert.equal(run.handoff, true)
  sendBack(run, 0, '需求变更')
  assert.equal(checks[3].title, tool.title)
  assert.ok(checks.every(c => !c.evidence && c.state === '待处理'))
  assert.ok(run.events.some(event => event.message.includes('回归异常')))
  for (const i of [0, 1, 2]) pass(run, i)
  start(run, 3)
  resolveCheck(run, 3, true, '退回前的回执', old)
  assert.equal(checks[3].state, '等待回执')
  assert.equal(create().checks[0].length, 3)
})

test('未来阶段扩展仅在轮到时发起，退回前序阶段会清除后续结果', () => {
  const run = create()
  addCheck(run, 1, { ...tool, trigger: '前置必检通过后' })
  const future = run.checks[1]
  assert.equal(future.at(-1).state, '待处理')
  for (const i of [0, 1, 2]) pass(run, i)
  submit(run)
  accept(run)
  pass(run, 3)
  assert.equal(future[3].state, '待处理')
  for (const i of [0, 1, 2, 3]) pass(run, i)
  assert.equal(future.at(-1).state, '等待回执')
  sendBack(run, 0, '评审范围变更')
  assert.equal(run.current, 0)
  assert.ok(run.checks.flat().every(c => c.state === '待处理' && !c.evidence))
})

test('自动触发的选检不阻止提交，跳过后回执无效', () => {
  const run = create()
  addCheck(run, 0, { ...tool, required: false, trigger: '前置必检通过后' })
  for (const i of [0, 1, 2]) pass(run, i)
  assert.equal(run.checks[0][3].state, '等待回执')
  const id = executionId(run, 3)
  submit(run)
  accept(run)
  assert.equal(run.checks[0][3].state, '已跳过')
  const snapshot = structuredClone(run)
  resolveCheck(run, 3, true, '延迟回执', id)
  resolveCheck(run, 0, true, '错配的人工项', id)
  assert.deepEqual(run, snapshot)
})
