const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')

// 故意使用非 UTC+8 时区，验证展示不跟随访问者电脑时区。
process.env.TZ = 'America/Los_Angeles'

const root = path.resolve(__dirname, '..')
const sourcePath = path.join(root, 'src', 'utils', 'dateTime.ts')
const source = fs.readFileSync(sourcePath, 'utf8')
const output = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
}).outputText
const moduleUnderTest = { exports: {} }
new Function('exports', 'module', output)(moduleUnderTest.exports, moduleUnderTest)
const {
  formatBeijingDateTime,
  formatAnalysisDuration,
  getBeijingDateTimePresentation,
  beijingDateTimeToUtcIso,
} = moduleUnderTest.exports

test('UTC timestamps cross the day boundary consistently in Beijing time', () => {
  for (const value of ['2026-12-15T16:51:14+00:00', '2026-12-15T16:51:14Z']) {
    assert.equal(formatBeijingDateTime(value), '2026-12-16 00:51:14')
  }

  const presentation = getBeijingDateTimePresentation('2026-12-15T16:51:14+00:00')
  assert.equal(presentation.text, '2026-12-16 00:51:14')
  assert.equal(presentation.status, 'beijing')
})

test('empty date values use a dash and do not acquire a source suffix', () => {
  for (const value of [null, undefined, '']) {
    assert.equal(formatBeijingDateTime(value), '-')
    assert.deepEqual(getBeijingDateTimePresentation(value), { text: '-', status: 'empty' })
  }
})

test('unparseable legacy date is returned verbatim and marked as original', () => {
  const raw = 'legacy-run-time'
  const presentation = getBeijingDateTimePresentation(raw)
  assert.equal(presentation.status, 'original')
  assert.match(presentation.text, new RegExp(`^${raw}`))
  assert.doesNotMatch(presentation.text, /Invalid Date/)
})

test('timezone-less legacy value is interpreted as UTC, not local time', () => {
  assert.equal(formatBeijingDateTime('2026-12-15T16:51:14'), '2026-12-16 00:51:14')
  assert.equal(formatBeijingDateTime('2026-12-15 16:51:14'), '2026-12-16 00:51:14')
  assert.equal(formatBeijingDateTime('2026-12-15T16:51:14.123456'), '2026-12-16 00:51:14')
})

test('invalid calendar timestamps stay original instead of rolling into March', () => {
  for (const value of ['2026-02-31', '2026-02-31 00:00:00', '2026-13-01T00:00:00', '2026-12-15T25:00:00']) {
    const presentation = getBeijingDateTimePresentation(value)
    assert.equal(presentation.status, 'original', value)
    assert.match(presentation.text, /原始时间/, value)
    assert.doesNotMatch(presentation.text, /2026-03-03/, value)
  }
})

test('Beijing audit range boundaries convert to the correct UTC instants', () => {
  assert.equal(
    beijingDateTimeToUtcIso('2026-12-16 00:00:00'),
    '2026-12-15T16:00:00.000Z',
  )
  assert.equal(
    beijingDateTimeToUtcIso('2026-12-16T23:59:59'),
    '2026-12-16T15:59:59.000Z',
  )
  assert.equal(beijingDateTimeToUtcIso('2026-02-31 00:00:00'), undefined)
  assert.equal(beijingDateTimeToUtcIso('not-a-date'), undefined)
})

test('analysis duration distinguishes missing, invalid, millisecond and second values', () => {
  assert.equal(formatAnalysisDuration(null), '-')
  assert.equal(formatAnalysisDuration(undefined), '-')
  for (const value of [-1, -0.5, Number.NaN, Number.POSITIVE_INFINITY, Number.NEGATIVE_INFINITY]) {
    assert.equal(formatAnalysisDuration(value), '-')
  }

  assert.equal(formatAnalysisDuration(0), '0 ms')
  assert.equal(formatAnalysisDuration(746), '746 ms')
  assert.equal(formatAnalysisDuration(999), '999 ms')
  assert.equal(formatAnalysisDuration(1000), '1.00秒')
  assert.equal(formatAnalysisDuration(7469), '7.47秒')
})

test('all system timestamp views use Beijing formatting and explicit labels', () => {
  const expectations = [
    ['src/views/RunHistoryView.vue', /label="开始时间（北京时间）"/],
    ['src/components/EvidencePanel.vue', /（北京时间）/],
    ['src/views/AnalysisView.vue', /formatBeijingDateTime\(item\.updated_at/],
    ['src/views/DatasetDetail.vue', /formatBeijingDateTime\(row\.created_at\)/],
    ['src/views/UserManagementView.vue', /formatBeijingDateTime\(s\)/],
    ['src/views/ReportView.vue', /formatBeijingDateTime\(iso\)/],
    ['src/views/EvaluationView.vue', /formatBeijingDateTime\(iso\)/],
    ['src/views/AuditLogView.vue', /getBeijingDateTimePresentation\(iso\)/],
    ['src/views/MetricsView.vue', /formatBeijingDateTime\(m\.updated_at\)/],
    ['src/views/MetricsView.vue', /formatBeijingDateTime\(item\.effective_at\)/],
    ['src/views/MetricsView.vue', /formatBeijingDateTime\(selectedRevision\.effective_at\)/],
  ]
  for (const [relative, pattern] of expectations) {
    const view = fs.readFileSync(path.join(root, relative), 'utf8')
    assert.match(view, pattern, relative)
    assert.doesNotMatch(view, /iso\.replace\('T', ' '\)\.slice\(0, 19\)/, relative)
  }
})

test('original timestamp text is not suffixed a second time by templates', () => {
  const files = [
    'src/components/EvidencePanel.vue',
    'src/views/AnalysisView.vue',
    'src/views/RunHistoryView.vue',
    'src/views/AuditLogView.vue',
  ]
  for (const relative of files) {
    const view = fs.readFileSync(path.join(root, relative), 'utf8')
    assert.doesNotMatch(view, /status === 'original'[\s\S]{0,180}原始时间/, relative)
  }
  const metrics = fs.readFileSync(path.join(root, 'src/views/MetricsView.vue'), 'utf8')
  assert.doesNotMatch(metrics, /formatBeijingDateTime\([^)]*\)\s*}}（北京时间）/)
})
