const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')

const root = path.join(__dirname, '..')
const read = (relative) => fs.readFileSync(path.join(root, relative), 'utf8')

function loadTs(relative, exportName) {
  const source = read(relative)
  const output = ts.transpileModule(source, {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2020,
      esModuleInterop: true,
    },
  }).outputText
  const moduleUnderTest = { exports: {} }
  new Function('exports', 'module', output)(moduleUnderTest.exports, moduleUnderTest)
  return moduleUnderTest.exports[exportName]
}

const normalizeDatasetTab = loadTs('src/utils/datasetNavigation.ts', 'normalizeDatasetTab')
const shouldConsumeShareIntent = loadTs('src/utils/shareIntent.ts', 'shouldConsumeShareIntent')

test('share intent waits for detail and permission, then is consumed only once', () => {
  const base = { share: '1', detailReady: true, canManage: true, consumed: false }
  assert.equal(shouldConsumeShareIntent(base), true)
  assert.equal(shouldConsumeShareIntent({ ...base, consumed: true }), false)
  assert.equal(shouldConsumeShareIntent({ ...base, detailReady: false }), false)
  assert.equal(shouldConsumeShareIntent({ ...base, canManage: false }), false)
  assert.equal(shouldConsumeShareIntent({ ...base, share: undefined }), false)
  // 无权限时不能提前清除；权限稍后就绪仍可打开。
  assert.equal(shouldConsumeShareIntent({ ...base, canManage: false }), false)
  assert.equal(shouldConsumeShareIntent({ ...base, canManage: true }), true)
})

test('dataset tab whitelist falls back to data for invalid or unsupported relations', () => {
  assert.equal(normalizeDatasetTab('data', true), 'data')
  assert.equal(normalizeDatasetTab('fields', true), 'fields')
  assert.equal(normalizeDatasetTab('relations', true), 'relations')
  assert.equal(normalizeDatasetTab('relations', false), 'data')
  assert.equal(normalizeDatasetTab('evil', true), 'data')
  assert.equal(normalizeDatasetTab('', true), 'data')
  assert.equal(normalizeDatasetTab(['fields'], true), 'data')
})

test('business list uses Detail and explicit relation/share deep links', () => {
  const view = read('src/views/DatasetView.vue')
  assert.match(view, />\s*详情\s*<\/el-button>/)
  assert.doesNotMatch(view, />\s*预览\s*<\/el-button>/)
  assert.match(view, /v-if="row\.kind === 'business'"[\s\S]{0,240}?关联关系/)
  assert.match(view, /query:\s*\{\s*tab:\s*'relations'\s*\}/)
  assert.match(view, /query:\s*\{\s*share:\s*'1'\s*\}/)
  // 数据字典仍保留“查看说明”，不被业务列表改名误伤。
  assert.match(view, /查看说明/)
})

test('detail synchronizes tabs and consumes one-time share intent', () => {
  const view = read('src/views/DatasetDetail.vue')
  assert.match(view, /v-model="activeTab"/)
  assert.match(view, /name="data"/)
  assert.match(view, /name="fields"/)
  assert.match(view, /name="relations"/)
  assert.match(view, /normalizeDatasetTab/)
  assert.match(view, /@tab-change="onTabChange"/)
  assert.match(view, /watch\(\s*\[\(\) => route\.query\.tab, supportsRelations, summary\],\s*syncTabFromRoute,\s*\{\s*immediate: true\s*\},?\s*\)/)
  assert.match(view, /const detailReady = !!summary\.value[\s\S]{0,180}?summary\.value\.dataset_id === props\.datasetId[\s\S]{0,100}?if \(!detailReady\) return/)
  assert.match(view, /router\.replace\(\{[\s\S]{0,180}tab: next === 'data' \? undefined : next/)
  assert.match(view, /const detailReady = ds\.currentDatasetId === datasetId[\s\S]{0,140}?ds\.currentDetail\?\.dataset_id === datasetId/)
  assert.match(view, /requestSeq === relationRequestSeq/)
  assert.match(view, /relationError\.value = e instanceof DataPilotApiError/)
  assert.match(view, /title="relationError"/)
  assert.match(view, /route\.query\.share !== '1'/)
  assert.match(view, /openShare\(\)/)
  assert.match(view, /delete query\.share/)
  assert.match(view, /重命名/)
})
