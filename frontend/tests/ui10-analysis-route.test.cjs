const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')

const sourcePath = path.join(__dirname, '..', 'src', 'utils', 'analysisRoute.ts')
const source = fs.readFileSync(sourcePath, 'utf8')
const output = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
}).outputText
const moduleUnderTest = { exports: {} }
new Function('exports', 'module', output)(moduleUnderTest.exports, moduleUnderTest)
const { parseAnalysisRoute, buildAnalysisQuery } = moduleUnderTest.exports

test('route keeps only dataset/session/run identifiers', () => {
  assert.deepEqual(buildAnalysisQuery({
    datasetId: ' ds-1 ',
    sessionId: 's1',
    runId: 'r1',
  }), { datasetId: 'ds-1', sessionId: 's1', runId: 'r1' })
  assert.deepEqual(buildAnalysisQuery({ datasetId: 'd1', sessionId: null, runId: null }), {
    datasetId: 'd1',
  })
})

test('missing ids remain absent and repeated/array values are malformed', () => {
  assert.deepEqual(parseAnalysisRoute({}), {
    datasetId: null, sessionId: null, runId: null, malformed: false,
  })
  const repeated = parseAnalysisRoute({ sessionId: ['s1', 's2'] })
  assert.equal(repeated.sessionId, null)
  assert.equal(repeated.malformed, true)
  const tooLong = parseAnalysisRoute({ runId: 'x'.repeat(129) })
  assert.equal(tooLong.malformed, true)
})

test('parse does not copy question, result, answer or token parameters', () => {
  const parsed = parseAnalysisRoute({
    datasetId: 'd1',
    sessionId: 's1',
    runId: 'r1',
    question: '秘密问题',
    answer: '秘密答案',
    result: '[]',
    token: 'secret',
  })
  assert.deepEqual(parsed, {
    datasetId: 'd1', sessionId: 's1', runId: 'r1', malformed: false,
  })
  assert.equal(JSON.stringify(parsed).includes('秘密'), false)
  assert.equal(JSON.stringify(parsed).includes('secret'), false)
})
