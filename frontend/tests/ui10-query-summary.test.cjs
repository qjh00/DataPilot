const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')

const sourcePath = path.join(__dirname, '..', 'src', 'utils', 'querySummary.ts')
const output = ts.transpileModule(fs.readFileSync(sourcePath, 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
}).outputText
const moduleUnderTest = { exports: {} }
new Function('exports', 'module', output)(moduleUnderTest.exports, moduleUnderTest)
const { describeQueryConditions, extractClarificationAnswers } = moduleUnderTest.exports

const fields = [
  { id: 'f-date', label: '订单日期' },
  { id: 'f-channel', label: '渠道' },
]

test('actual evidence distinguishes all-time from inherited date filter', () => {
  assert.equal(describeQueryConditions({ time_range: null, filters: [] }, fields).time,
    '全部时间（未设置时间过滤）')
  const filtered = describeQueryConditions({
    time_range: { start: '2020-01-01', end: '2020-01-31' },
    filters: [{ field_id: 'f-channel', op: 'eq', value: '淘宝' }],
  }, fields)
  assert.equal(filtered.time, '2020-01-01 至 2020-01-31')
  assert.deepEqual(filtered.filters, ['渠道 等于 淘宝'])
})

test('backend safe projection renders nested time and filter labels without internal ids', () => {
  const result = describeQueryConditions({
    query_scope: {
      available: true,
      time_range: {
        kind: 'absolute',
        start: '2020-01-01',
        end: '2020-01-31',
        field: { field_label: '订单日期' },
      },
      filters: [
        { field: { field_label: '渠道' }, op: 'eq', value: '淘宝' },
      ],
    },
  })
  assert.equal(result.time, '订单日期：2020-01-01 至 2020-01-31')
  assert.deepEqual(result.filters, ['渠道 等于 淘宝'])
  assert.equal(JSON.stringify(result).includes('field_id'), false)
})

test('unknown field uses business-safe fallback and missing evidence is unknown', () => {
  const result = describeQueryConditions({
    filters: [{ field_id: 'secret-hash', op: 'in', value: ['京东', '天猫'] }],
  }, fields)
  assert.equal(result.filters[0], '查询字段 属于 京东、天猫')
  assert.equal(describeQueryConditions(null).time, '暂无证据')
})

test('clarification answers retain rounds and Chinese labels', () => {
  const answers = extractClarificationAnswers([
    { event_type: 'run.created', payload: {} },
    {
      event_type: 'run.clarification_answered',
      payload: {
        round: 1,
        answers: [{ question_id: 'q1', question: '总销售额按哪个字段？', answer: '实付金额(元)' }],
      },
    },
    {
      event_type: 'run.clarification_answered',
      payload: {
        round: 2,
        answers: [{ question_id: 'q2', question: '时间范围？', answer: '2026年8月' }],
      },
    },
  ])
  assert.equal(answers.length, 2)
  assert.deepEqual(answers.map(a => a.round), [1, 2])
  assert.equal(answers[0].answer, '实付金额(元)')
})

test('missing answer events are empty, not fabricated', () => {
  assert.deepEqual(extractClarificationAnswers([]), [])
  assert.deepEqual(extractClarificationAnswers(null), [])
  assert.deepEqual(extractClarificationAnswers([
    { event_type: 'run.clarification_answered', payload: {} },
  ]), [])
})
