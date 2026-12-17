const test = require('node:test')
const assert = require('node:assert/strict')
const { readFileSync } = require('node:fs')
const { resolve } = require('node:path')
const vm = require('node:vm')
const ts = require('typescript')

const root = resolve(__dirname, '..')
const viewPath = resolve(root, 'src/views/MetricsView.vue')
const view = readFileSync(viewPath, 'utf8')

function helpers() {
  const match = view.match(/\/\/ ui10-pure-start([\s\S]*?)\/\/ ui10-pure-end/)
  assert.ok(match, 'MetricsView must expose UI10 pure helpers between markers')
  const context = {}
  vm.createContext(context)
  const script = ts.transpileModule(match[1], {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.None },
  }).outputText
  vm.runInContext(`${script}\nthis.result = {
    SAME_FIELD_RATIO_ERROR,
    DESCRIPTION_REVIEW_WARNING,
    isSameFieldRatio,
    ratioMappingError,
    countRatioAvailability,
    v1Description,
    reconcileV1Description,
  }`, context)
  return context.result
}

const textFields = [
  { field_id: 'f_order', internal_name: 'c_1', effective_type: 'text' },
  { field_id: 'f_customer', internal_name: 'c_2', effective_type: 'text' },
]

function template(overrides = {}) {
  return {
    template_id: 'T-04',
    name: '计数比值（同一筛选范围）',
    kind: 'ratio',
    scale: 100,
    roles: [
      { role_id: 'numerator_id', expected_type: 'text', required: true },
      { role_id: 'denominator_id', expected_type: 'text', required: true },
    ],
    ...overrides,
  }
}

test('UI10 same-field ratio detection covers IDs and normalized internal columns', () => {
  const h = helpers()
  assert.equal(
    h.isSameFieldRatio({
      version: 'v2',
      numerator: { field_id: 'f_order' },
      denominator: { field_id: 'f_order' },
    }),
    true,
  )
  assert.equal(
    h.isSameFieldRatio({
      version: 'v2',
      numerator: { field_id: 'f_order' },
      denominator: { field_id: 'f_alias' },
    }, [
      ...textFields,
      { field_id: 'f_alias', internal_name: 'C_1', effective_type: 'text' },
    ]),
    true,
  )
  assert.equal(
    h.isSameFieldRatio({
      version: 'v2',
      numerator: { field_id: 'f_order' },
      denominator: { field_id: 'f_customer' },
    }, textFields),
    false,
  )
  assert.equal(h.isSameFieldRatio({ version: 'v1', field_id: 'f_order' }), false)
})

test('UI10 template mapping gives specific same-field error and accepts distinct fields', () => {
  const h = helpers()
  const t = template()
  const same = h.ratioMappingError(t, {
    numerator_id: 'f_order',
    denominator_id: 'f_order',
  }, textFields)
  assert.match(same, /^分子和分母不能使用同一字段/)
  assert.equal(h.ratioMappingError(t, {
    numerator_id: 'f_order',
    denominator_id: 'f_customer',
  }, textFields), '')
  assert.match(h.ratioMappingError(template({ template_id: 'T-05' }), {
    numerator_id: 'f_order',
    denominator_id: 'f_order',
  }, textFields), /同一字段/)
})

test('UI10 count-ratio template requires two distinguishable compatible fields', () => {
  const h = helpers()
  assert.equal(h.countRatioAvailability(template(), textFields).available, true)

  const one = h.countRatioAvailability(template(), [textFields[0]])
  assert.equal(one.available, false)
  assert.match(one.reason, /两个可区分的标识字段/)
  assert.match(one.reason, /当前仅有 1 个/)

  const sameInternal = h.countRatioAvailability(template(), [
    textFields[0],
    { field_id: 'f_alias', internal_name: 'C_1', effective_type: 'text' },
  ])
  assert.equal(sameInternal.available, false)
  assert.match(sameInternal.reason, /两个可区分/)

  assert.equal(h.countRatioAvailability(template({ template_id: 'T-03' }), [textFields[0]]).available, true)
})

test('UI10 v1 generated description uses name and visible formula', () => {
  const h = helpers()
  assert.equal(h.v1Description('销售金额', 'amount', 'sum'), '销售金额：SUM(amount)')
  assert.equal(h.v1Description('订单数', 'order_id', 'count_distinct'), '订单数：COUNT_DISTINCT(order_id)')
})

test('UI10 system and blank descriptions track name/field/aggregation changes', () => {
  const h = helpers()
  const old = {
    oldName: '销售金额',
    oldFieldName: 'amount',
    oldAggregation: 'sum',
    oldDescription: '销售金额：SUM(amount)',
    nextName: '订单金额',
    nextFieldName: 'amount',
    nextAggregation: 'avg',
    requestedDescription: '销售金额：SUM(amount)',
    descriptionEdited: false,
  }
  const renamed = h.reconcileV1Description({ ...old, nextAggregation: 'sum' })
  assert.equal(renamed.description, '订单金额：SUM(amount)')
  assert.equal(renamed.warning, '')

  const changed = h.reconcileV1Description(old)
  assert.equal(changed.description, '订单金额：AVG(amount)')
  assert.equal(changed.warning, '')

  const blank = h.reconcileV1Description({ ...old, oldDescription: null, requestedDescription: '' })
  assert.equal(blank.description, '订单金额：AVG(amount)')
  assert.equal(blank.warning, '')

  const restoredSystem = h.reconcileV1Description({
    ...old,
    requestedDescription: old.oldDescription,
    descriptionEdited: true,
  })
  assert.equal(restoredSystem.description, '订单金额：AVG(amount)')
  assert.equal(restoredSystem.warning, '')
})

test('UI10 custom and simultaneously edited descriptions are preserved with warning', () => {
  const h = helpers()
  const input = {
    oldName: '销售金额',
    oldFieldName: 'amount',
    oldAggregation: 'sum',
    oldDescription: '只统计已完成订单',
    nextName: '销售金额',
    nextFieldName: 'order_id',
    nextAggregation: 'count',
    requestedDescription: '只统计已完成订单',
    descriptionEdited: false,
  }
  const preserved = h.reconcileV1Description(input)
  assert.equal(preserved.description, '只统计已完成订单')
  assert.equal(preserved.warning, '指标定义已变化，请核对说明')

  const renamed = h.reconcileV1Description({ ...input, nextName: '订单数' })
  assert.equal(renamed.description, '只统计已完成订单')
  assert.match(renamed.warning, /请核对说明/)

  const edited = h.reconcileV1Description({
    ...input,
    oldDescription: '销售金额：SUM(amount)',
    requestedDescription: '用户刚写的新口径',
    descriptionEdited: true,
  })
  assert.equal(edited.description, '用户刚写的新口径')
  assert.match(edited.warning, /请核对说明/)

  const cleared = h.reconcileV1Description({
    ...input,
    requestedDescription: '',
    descriptionEdited: true,
  })
  assert.equal(cleared.description, '')
  assert.equal(cleared.warning, '')
})

test('UI10 historical warning is deterministic and edit/delete/query actions remain', () => {
  assert.match(view, /口径待确认：分子与分母使用同一字段，结果可能恒为 100%/)
  assert.match(view, /v-if="sameFieldRatio\(m\.definition\)"/)
  assert.match(view, /@click="openEditMetric\(m\)"/)
  assert.match(view, /@click="removeMetric\(m\)"/)
  assert.doesNotMatch(view, /sameFieldRatio[\s\S]{0,240}disabled/)
})

test('UI10 dialog is about 640px, narrow-screen adaptive and textarea is four rows/resizable', () => {
  assert.match(view, /:title="editingMetric \? '编辑指标' : '新建指标'"[\s\S]{0,120}width="640px"/)
  assert.match(view, /class="metric-form-dialog"/)
  assert.match(view, /:rows="4"/)
  assert.match(view, /resize="vertical"/)
  assert.match(view, /\.metric-form-dialog[^{]*\{[^}]*max-width:\s*calc\(100vw - 32px\)/)
  assert.match(view, /@media \(max-width:\s*680px\)/)
})

test('UI10 formula preview has independent compact class and preserves colors without weakening other formulas', () => {
  assert.match(view, /class="formula-readonly formula-compact"/)
  assert.match(view, /\.formula-compact\s*\{[^}]*font-size:\s*13px;[^}]*font-weight:\s*500/)
  assert.match(view, /\.formula-readonly\s*\{[^}]*color:\s*#1d3f73/)
  assert.match(view, /\.formula-preview\s*\{[^}]*background:\s*#f4f8fd/)
  assert.match(view, /\.formula-readonly\s*\{[^}]*font-size:\s*15px;[^}]*font-weight:\s*700/)
})

test('UI10 template submit is blocked on same field and unavailable count-ratio dataset', () => {
  assert.match(view, /const templateRatioError = computed/)
  assert.match(view, /v-if="templateRatioError"[^>]*:title="templateRatioError"/)
  assert.match(view, /:disabled="Boolean\(templateRatioError\) \|\| !selectedCountRatioAvailability\.available"/)
  assert.match(view, /if \(templateRatioError\.value\)/)
  assert.match(view, /const templateUnavailableReason = computed|function templateUnavailableReason/)
  assert.match(view, /if \(reason\)[\s\S]*?return/)
})
