// Interactive design only. A run owns its checks, including any extensions.
// No credentials, service connections or real deployment commands are used.
export type Kind = '人工检查' | '外部流程' | '外部工具'
export type Trigger = '手动发起' | '前置必检通过后'
export interface Rule {
  title: string
  kind: Kind
  target: string
  criteria: string
  required: boolean
  trigger: Trigger
}
export interface Check extends Rule {
  state: '待处理' | '等待回执' | '已通过' | '未通过' | '已跳过'
  evidence: string
  attempt: number
}

function manual(title: string, criteria: string): Rule {
  return { title, criteria, kind: '人工检查', required: true, trigger: '手动发起', target: '' }
}
function external(kind: '外部流程' | '外部工具', title: string, target: string, criteria: string): Rule {
  return { title, kind, target, criteria, required: true, trigger: '前置必检通过后' }
}

export const stages = [
  {
    name: '产品阶段', owner: '产品经理', goal: '明确需求边界和验收标准，交给研发评估。',
    rules: [
      manual('确认需求范围', '关联需求文档，列明本次变更、排除项与影响范围'),
      manual('制定验收标准', '补齐正常、异常及边界场景的预期结果'),
      external('外部流程', '需求评审', '飞书审批 · 需求评审', '产品、研发、测试共同确认本版需求'),
    ],
  },
  {
    name: '研发阶段', owner: '研发负责人', goal: '锁定提交版本，完成代码评审和自测后提测。',
    rules: [
      manual('技术方案与影响分析', '说明接口、数据变更和回滚方式'),
      external('外部流程', '代码评审', '代码库 · 合并请求', '评审通过且所有阻断意见已解决'),
      external('外部工具', '构建与冒烟测试', 'CI · 测试环境', '构建成功，核心链路冒烟用例全部通过'),
      manual('提交提测单', '填写制品版本、部署环境和已知风险'),
    ],
  },
  {
    name: '测试阶段', owner: '测试负责人', goal: '核对变更风险与回归结果，确认是否具备预发条件。',
    rules: [
      manual('影响分析与用例评审', '用例覆盖验收标准、关联应用和历史缺陷'),
      external('外部工具', 'SQL 变更检查', 'SQL 审核平台', '所有变更已审核或确认无数据库变更'),
      external('外部工具', '自动化回归', '自动化测试平台', '核心用例全部通过，无阻断失败'),
      manual('缺陷复核与测试报告', '无未关闭的阻断缺陷，测试报告已评审'),
    ],
  },
  {
    name: '预发阶段', owner: '产品经理', goal: '在预发环境验证候选版本，完成业务验收。',
    rules: [
      external('外部工具', '预发部署', 'CD · 预发环境', '部署成功，制品版本与提测单一致'),
      manual('预发回归', '确认环境配置与核心业务链路符合预期'),
      external('外部流程', '产品验收', '飞书审批 · 预发验收', '产品逐项确认本次发布的验收标准'),
    ],
  },
  {
    name: '上线阶段', owner: '发布负责人', goal: '按批准的发布窗口上线，核对生产验证结果。',
    rules: [
      external('外部流程', '发布审批', '发布平台 · 变更单', '发布窗口、发布范围与回滚预案均获批'),
      external('外部工具', '生产部署', 'CD · 生产环境', '部署成功，制品摘要与已验收版本一致'),
      external('外部工具', '日志与指标观察', '监控平台', '观察期内错误率和响应时长未超阈值'),
      manual('线上验收', '核心链路验证通过，产品与测试确认上线结果'),
    ],
  },
  {
    name: '结束', owner: '项目负责人', goal: '归档发布证据，登记遗留项后关闭流水线。',
    rules: [
      manual('核对交付结果', '确认上线结论，登记遗留问题、负责人及跟进时间'),
      external('外部工具', '归档交付材料', '项目知识库', '需求、测试报告、部署与验收记录均归档成功'),
    ],
  },
]

function pending(rule: Rule): Check {
  return { ...rule, state: '待处理', evidence: '', attempt: 0 }
}

export interface Pipeline {
  id: string
  title: string
  app: string
  version: string
  mine: boolean
  current: number
  handoff: boolean
  closed: boolean
  checks: Check[][]
  events: { time: string; stage: string; message: string }[]
}

function record(run: Pipeline, message: string, index = run.current) {
  const time = new Date().toLocaleTimeString('zh-CN', { hour12: false })
  run.events.unshift({ time, stage: stages[index].name, message })
}

export function createPipeline(id: string, title: string, app: string, version: string,
  current = 0, passed = 0, mine = true): Pipeline {
  const run: Pipeline = {
    id, title, app, version, current, mine, handoff: false, closed: false, events: [],
    checks: stages.map(stage => stage.rules.map(pending)),
  }
  for (const [i, checks] of run.checks.entries()) {
    for (const [j, check] of checks.slice(0, i < current ? checks.length : i === current ? passed : 0).entries()) {
      check.state = '已通过'
      check.evidence = `示例凭证 · ${id}-S${i + 1}-C${j + 1}`
    }
  }
  record(run, current ? '载入示例进度，前序阶段已验收' : '创建流水线')
  triggerReady(run)
  return run
}

export function samples() {
  return [
    createPipeline('PL-1042', '订单退款规则调整', '交易中台', 'v2.8.0', 2, 2),
    createPipeline('PL-1041', '客户标签批量导入', 'CRM', 'v4.3.1', 1, 1),
    createPipeline('PL-1040', '运单轨迹查询优化', '物流平台', 'v3.1.0', 3, 1),
    createPipeline('PL-1039', '结算单导出字段调整', '结算中心', 'v2.7.4', 4, 2, false),
    createPipeline('PL-1038', '库存预警策略配置', '仓储平台', 'v1.5.0', 0, 1, false),
  ]
}

export function blockers(checks: Check[]) {
  return checks.filter(c => c.required && c.state !== '已通过')
}
export function available(checks: Check[], index: number) {
  return !blockers(checks.slice(0, index)).length
}
// Checks are append-only in the demo. Retries and re-entry after a return
// increment the attempt, so a receipt cannot satisfy a different execution.
export function executionId(run: Pipeline, index: number) {
  const attempt = run.checks[run.current][index].attempt
  return `${run.id}-S${run.current + 1}-C${index + 1}-A${attempt}`
}
export function start(run: Pipeline, index: number) {
  const checks = run.checks[run.current]
  const check = checks[index]
  if (run.closed || run.handoff || !check || check.kind === '人工检查' ||
    !available(checks, index) || !['待处理', '未通过'].includes(check.state)) return
  check.state = '等待回执'
  check.attempt++
  check.evidence = ''
  record(run, `模拟发起「${check.title}」 · ${check.target} · ${executionId(run, index)}`)
}
function triggerReady(run: Pipeline) {
  run.checks[run.current].forEach((c, i) => {
    if (c.state === '待处理' && c.trigger === '前置必检通过后') start(run, i)
  })
}

export function resolveCheck(run: Pipeline, index: number, pass: boolean, evidence: string, receiptId?: string) {
  const checks = run.checks[run.current]
  const check = checks[index]
  if (run.handoff || run.closed || !check || !available(checks, index) || check.state === '已通过' ||
    (check.kind === '人工检查' ? !!receiptId : check.state !== '等待回执' || receiptId !== executionId(run, index)) ||
    !evidence.trim()) return
  check.state = pass ? '已通过' : '未通过'
  check.evidence = evidence.trim()
  record(run, `${check.title} · ${check.state} · ${check.evidence}`)
  if (pass) triggerReady(run)
}

export function addCheck(run: Pipeline, stage: number, rule: Rule) {
  if (run.handoff || run.closed || stage < run.current || !run.checks[stage] ||
    !rule.title.trim() || !rule.criteria.trim() || (rule.kind !== '人工检查' && !rule.target.trim())) return
  run.checks[stage].push(pending(rule))
  record(run, `新增${rule.kind}「${rule.title}」 · ${rule.required ? '必检' : '选检'}`, stage)
  if (stage === run.current) triggerReady(run)
}

export function submit(run: Pipeline) {
  if (run.closed || run.handoff || blockers(run.checks[run.current]).length) return
  for (const c of run.checks[run.current]) {
    if (!c.required && (c.state === '待处理' || c.state === '等待回执')) {
      c.state = '已跳过'
      record(run, `跳过未完成的选检「${c.title}」`)
    }
  }
  if (run.current === stages.length - 1) {
    run.closed = true
    record(run, '归档完成，已关闭流水线')
  } else {
    run.handoff = true
    record(run, '提交至' + stages[run.current + 1].name + '，等待受理')
  }
}
export function accept(run: Pipeline) {
  if (!run.handoff || run.closed) return
  run.handoff = false
  run.current++
  record(run, stages[run.current].owner + '已受理')
  triggerReady(run)
}
export function sendBack(run: Pipeline, target: number, reason: string) {
  if (run.closed || !reason.trim() || !run.checks[target] || target > run.current ||
    (target === run.current && !run.handoff)) return
  record(run, `退回${stages[target].name} · ${reason.trim()}`, run.current + Number(run.handoff))
  run.handoff = false
  run.current = target
  for (const checks of run.checks.slice(target)) {
    for (const c of checks) {
      c.state = '待处理'
      c.evidence = ''
    }
  }
  triggerReady(run)
}
