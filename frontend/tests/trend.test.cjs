const test = require('node:test')
const assert = require('node:assert/strict')

const { getTrendPresentation } = require('../src/utils/trend.ts')

test('month/quarter/week metadata produces explicit trend labels', () => {
  for (const grain of ['month', 'quarter', 'week']) {
    const trend = getTrendPresentation([
      { name: 'trade_date', data_type: 'text', semantic: 'time_period', time_grain: grain },
      { name: 'sum_amount', data_type: 'real' },
    ])
    assert.equal(trend.grain, grain)
    assert.equal(trend.columnName, 'trade_date')
    assert.match(trend.title, /trade_date/)
    assert.match(trend.noZeroFill, /不代表 0/)
  }
})

test('legacy columns and unknown grain do not show trend hints', () => {
  assert.equal(getTrendPresentation([{ name: 'channel', data_type: 'text' }]), null)
  assert.equal(getTrendPresentation([
    { name: 'd', data_type: 'text', semantic: 'time_period', time_grain: 'year' },
  ]), null)
  assert.equal(getTrendPresentation(undefined), null)
})
