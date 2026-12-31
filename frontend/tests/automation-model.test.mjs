import assert from 'node:assert/strict'
import test from 'node:test'
import { environmentDraft, sceneDraft, variablesFromRows } from '../src/automation/model.ts'

const env = {
  id: 'dev', name: ' DEV ', baseUrl: ' https://dev.example/api ', timeoutMs: 10000, variables: { orderId: ' 001 ' },
  departmentId: 'orders', businessLineId: 'delivery', revision: 2, canDelete: true,
}
const draft = {name:' 查询 ', caseIds:['b','a'],departmentId:'orders',businessLineId:'delivery'}

test('场景仅提交有序用例引用，归属和环境配置单独处理',()=>{
  for (const key of ['departmentId','businessLineId']){
    assert.throws(()=>environmentDraft({...env,[key]:''}),/部门和业务线/)
    assert.throws(()=>sceneDraft({...draft,[key]:''}),/部门和业务线/)
  }
  assert.deepEqual(sceneDraft({...draft,cases:[{}],service:'legacy',environmentId:'dev'}),{name:'查询',caseIds:['b','a']})
  for(const caseIds of [[],['a','a'],[''],Array(31).fill('a')])assert.throws(()=>sceneDraft({...draft,caseIds}))
})

test('环境只提交公共配置字段，保留非空参数值中的空格', () => {
  const target = environmentDraft(env)
  assert.deepEqual(target, {
    name: 'DEV', baseUrl: 'https://dev.example/api', timeoutMs: 10000,
    variables: { orderId: ' 001 ' },
  })
  assert.notEqual(target.variables, env.variables)
  assert.equal(env.name, ' DEV ')
  assert.deepEqual(environmentDraft({ ...env, variables: {} }).variables, {})
})

test('环境表单先检查去空格后的重名，区分大小写并安全处理对象原型同名键', () => {
  const row = { key: 'tenant', value: ' dev ' }
  assert.throws(() => variablesFromRows([row, { key: ' tenant ', value: 'uat' }]), /参数名重复/)
  assert.throws(() => variablesFromRows([{ key: ' ', value: 'dev' }]), /参数名/)
  const variables = variablesFromRows([row, { key: ' Tenant ', value: 'uat' }, { key: '__proto__', value: 'ok' }])
  assert.equal(variables.tenant, ' dev ')
  assert.equal(variables.Tenant, 'uat')
  assert.equal(variables.__proto__, 'ok')
  assert.ok(Object.hasOwn(environmentDraft({ ...env, variables }).variables, '__proto__'))
})

test('参数名、数量、值类型及长度在保存前校验', () => {
  const make = size => Object.fromEntries(Array.from({ length: size }, (_, i) => ['valid_' + i, '0']))
  const check = variables => environmentDraft({ ...env, variables })
  check(make(50))
  check({ ['X'.repeat(64)]: '中'.repeat(500), _id: '0', _ID: '1' })
  for (const bad of [[], null, make(51), { a: null }, { '': '1' }, { '1x': '1' }, { 'x-y': '1' },
    { ['X'.repeat(65)]: '1' }, { a: 1 }, { a: '' }, { a: '   ' }, { a: 'a\nb' }, { a: 'a'.repeat(501) },
    { a: '\ud800' }]) assert.throws(() => check(bad), /参数/)
})
