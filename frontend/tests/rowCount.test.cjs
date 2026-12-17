const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')

// 复用项目已有 TypeScript 开发依赖在内存中转译，不新增前端测试框架或运行时依赖。
const sourcePath = path.join(__dirname, '..', 'src', 'utils', 'rowCount.ts')
const source = fs.readFileSync(sourcePath, 'utf8')
const output = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
}).outputText
const moduleUnderTest = { exports: {} }
new Function('exports', 'module', output)(moduleUnderTest.exports, moduleUnderTest)
const { getRowCountSummary, getMatchedRowCountLabel } = moduleUnderTest.exports

test('legacy non-empty result only reports actual returned rows', () => {
  const summary = getRowCountSummary({ row_count: 500, total_row_count: 501, truncated: true })
  assert.equal(summary.primary, '返回 500 行')
  assert.match(summary.detail, /旧记录的完整行数口径未登记/)
  assert.doesNotMatch(summary.primary, /501|答案总数/)
  assert.equal(summary.isLegacy, true)
})

test('legacy empty result still explicitly means no matching data', () => {
  const summary = getRowCountSummary({ row_count: 0, total_row_count: 0, truncated: false })
  assert.equal(summary.primary, '0 行，无符合条件数据')
  assert.match(summary.detail, /旧记录/)
  assert.equal(summary.isLegacy, true)
})

test('new empty result has known zero answer total', () => {
  const summary = getRowCountSummary({
    row_count: 0,
    row_count_semantics_version: 1,
    answer_total_row_count: 0,
    answer_total_known: true,
    truncation_reason: null,
  })
  assert.equal(summary.primary, '0 行，无符合条件数据')
  assert.equal(summary.detail, '')
  assert.equal(summary.isLegacy, false)
})

test('user Top N and system unknown group total use different wording', () => {
  const top = getRowCountSummary({
    row_count: 3,
    row_count_semantics_version: 1,
    answer_total_row_count: 3,
    answer_total_known: true,
    truncation_reason: 'USER_LIMIT',
    user_limit: 3,
    truncated: true,
  })
  assert.match(top.primary, /前 3 项/)
  assert.match(top.detail, /不是系统返回上限截断/)

  const system = getRowCountSummary({
    row_count: 500,
    row_count_semantics_version: 1,
    answer_total_row_count: null,
    answer_total_known: false,
    truncation_reason: 'SYSTEM_LIMIT',
    truncated: true,
  })
  assert.match(system.primary, /答案总数未知/)
  assert.match(system.detail, /未执行额外的分组总数统计/)
  assert.doesNotMatch(system.primary, /超过 500 行/)
  assert.doesNotMatch(system.detail, /最多保留 500 行/)
  assert.match(system.detail, /系统返回上限/)
})

test('known single-table total and matched input count are explicit', () => {
  const summary = getRowCountSummary({
    row_count: 500,
    row_count_semantics_version: 1,
    matched_row_count: 600,
    answer_total_row_count: 600,
    answer_total_known: true,
    truncation_reason: 'SYSTEM_LIMIT',
    truncated: true,
  })
  assert.match(summary.primary, /符合条件共 600 行/)
  assert.equal(getMatchedRowCountLabel({
    row_count_semantics_version: 1,
    matched_row_count: 600,
  }), '匹配/参与计算的输入记录数：600')
  assert.equal(getMatchedRowCountLabel({ row_count_semantics_version: null }), null)
})

test('missing or invalid row counts are unknown, not zero or empty data', () => {
  for (const source of [null, undefined, {}, { row_count: null }, { row_count: 'bad' }]) {
    const summary = getRowCountSummary(source)
    assert.match(summary.primary, /暂无可用行数|行数未知/)
    assert.doesNotMatch(summary.primary, /无符合条件数据/)
  }
})

test('known total system truncation also avoids assuming a 500-row cap', () => {
  const summary = getRowCountSummary({
    row_count: 100,
    row_count_semantics_version: 1,
    answer_total_row_count: 150,
    answer_total_known: true,
    truncation_reason: 'SYSTEM_LIMIT',
    truncated: true,
  })
  assert.match(summary.primary, /显示前 100 行/)
  assert.doesNotMatch(summary.detail, /500 行/)
  assert.match(summary.detail, /系统返回上限/)
})
