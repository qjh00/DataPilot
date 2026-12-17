const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')

const sourcePath = path.join(__dirname, '..', 'src', 'utils', 'exportGuidance.ts')
const output = ts.transpileModule(fs.readFileSync(sourcePath, 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
}).outputText
const moduleUnderTest = { exports: {} }
new Function('exports', 'module', output)(moduleUnderTest.exports, moduleUnderTest)
const { chartExportDescription } = moduleUnderTest.exports

test('export guidance follows current chart and explains missing/unknown chart', () => {
  assert.equal(chartExportDescription({ available: true, chart_type: 'bar' }), '柱状图（当前选择）')
  assert.equal(chartExportDescription({ available: true, chart_type: 'line' }), '折线图（当前选择）')
  assert.match(chartExportDescription({ available: false }), /仅导出 CSV 与 Markdown/)
  assert.match(chartExportDescription(null), /仅导出 CSV 与 Markdown/)
  assert.match(chartExportDescription({ available: true }), /类型未登记/)
})

test('single export action keeps existing endpoint and Markdown evidence wording', () => {
  const view = fs.readFileSync(path.join(__dirname, '..', 'src/views/AnalysisView.vue'), 'utf8')
  assert.match(view, /chartExportDescription/)
  assert.match(view, /CSV：当前结果数据；PNG：/)
  assert.match(view, /结果口径与证据（Markdown）/)
  assert.match(view, /triggerExport\(run\.runId\)/)
  assert.doesNotMatch(view, /export_chart_type|chart_type.*export/i)
})
