const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { createPinia, setActivePinia } = require('pinia')

global.window = {
  setInterval: () => 1,
  clearInterval: () => {},
}

// 直接加载真实 run store；API 与 session 均为脚本化替身，不访问网络。
const storePath = path.join(__dirname, '..', 'src', 'stores', 'run.ts')
const source = fs.readFileSync(storePath, 'utf8')
const output = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
}).outputText

function loadRunStore(api) {
  const session = { sessionId: 's1', datasetId: 'd1' }
  const calls = { turns: 0, clarifications: 0, results: 0, evidence: 0 }
  const runsApi = {
    getRun: api.getRun,
    getRunResult: async (rid) => {
      calls.results += 1
      return api.getRunResult ? api.getRunResult(rid) : {
        columns: [{ name: 'channel', data_type: 'text' }],
        rows: [['JD']], row_count: 1, total_row_count: 1,
        truncated: false, empty: false, result_hash: 'h', result_version: 1,
      }
    },
    getRunEvidence: async (rid) => {
      calls.evidence += 1
      return api.getRunEvidence ? api.getRunEvidence(rid) : {
        run_id: rid, dataset_id: 'd1', executed_at: '2026-12-15T16:51:14+00:00',
        duration_ms: 1200, row_count: 1, total_row_count: 1, truncated: false,
      }
    },
    getRunExplanation: async () => { throw new Error('must not read explanation during restore') },
    generateRunExplanation: async () => { throw new Error('must not generate explanation during restore') },
    submitClarification: async () => { calls.clarifications += 1; return { run_id: 'r1' } },
  }
  const sessionsApi = {
    submitTurn: api.submitTurn || (async () => {
      calls.turns += 1
      return { run_id: 'new' }
    }),
  }
  const moduleUnderTest = { exports: {} }
  const localRequire = (id) => {
    if (id === 'pinia') return require('pinia')
    if (id === 'vue') return require('vue')
    if (id === '../api/runs') return runsApi
    if (id === '../api/sessions') return sessionsApi
    if (id === '../api/client') {
      return { DataPilotApiError: class DataPilotApiError extends Error {} }
    }
    if (id === './session') return { useSessionStore: () => session }
    throw new Error(`unexpected import ${id}`)
  }
  new Function('exports', 'require', 'module', output)(
    moduleUnderTest.exports, localRequire, moduleUnderTest,
  )
  setActivePinia(createPinia())
  const store = moduleUnderTest.exports.useRunStore()
  return { store, calls, session }
}

function state(overrides = {}) {
  return {
    run_id: 'r1', session_id: 's1', dataset_id: 'd1', state: 'SUCCEEDED',
    elapsed_ms: 1200, row_count: 1, total_row_count: 1, truncated: false,
    result_available: true, evidence_available: true, error: null, events: [],
    ...overrides,
  }
}

test('restore SUCCEEDED reads same run result/evidence and never submits a turn', async () => {
  const { store, calls } = loadRunStore({ getRun: async () => state({ question: '完整原问题' }) })
  assert.equal(await store.restoreRun('r1'), true)
  assert.equal(store.state, 'SUCCEEDED')
  assert.equal(store.question, '完整原问题')
  assert.equal(store.result.row_count, 1)
  assert.equal(store.evidence.run_id, 'r1')
  assert.equal(store.isTerminal, true)
  assert.equal(calls.turns, 0)
  assert.equal(calls.clarifications, 0)
  assert.equal(calls.results, 1)
  assert.equal(calls.evidence, 1)
})

test('restore EMPTY keeps empty result and stops without turn POST', async () => {
  const { store, calls } = loadRunStore({
    getRun: async () => state({ state: 'EMPTY', row_count: 0, result_available: true }),
    getRunResult: async () => ({
      columns: [], rows: [], row_count: 0, total_row_count: 0,
      truncated: false, empty: true, result_hash: 'h', result_version: 1,
    }),
  })
  assert.equal(await store.restoreRun('r1'), true)
  assert.equal(store.state, 'EMPTY')
  assert.equal(store.result.empty, true)
  assert.equal(store.polling, false)
  assert.equal(calls.turns, 0)
})

test('restore FAILED shows failure without requesting missing result artifacts', async () => {
  const { store, calls } = loadRunStore({
    getRun: async () => state({
      state: 'FAILED', result_available: false, evidence_available: false,
      error: { code: 'MODEL_ERROR', message: '失败' },
    }),
  })
  assert.equal(await store.restoreRun('r1'), true)
  assert.equal(store.state, 'FAILED')
  assert.equal(store.error.code, 'MODEL_ERROR')
  assert.equal(calls.results, 0)
  assert.equal(calls.evidence, 0)
  assert.equal(calls.turns, 0)
})

test('restore PENDING_CLARIFICATION stops polling and preserves questions', async () => {
  const clar = { schema_version: '1', questions: [{ question_id: 'q1', text: '哪个字段？' }] }
  const { store, calls } = loadRunStore({
    getRun: async () => state({
      state: 'PENDING_CLARIFICATION', result_available: false,
      evidence_available: false, clarification_json: clar,
    }),
  })
  assert.equal(await store.restoreRun('r1'), true)
  assert.equal(store.state, 'PENDING_CLARIFICATION')
  assert.deepEqual(store.clarification, clar)
  assert.equal(store.polling, false)
  assert.equal(calls.turns, 0)
  assert.equal(calls.clarifications, 0)
})

test('restore EXECUTING continues one-second polling and can be stopped', async () => {
  const { store, calls } = loadRunStore({
    getRun: async () => state({
      state: 'EXECUTING', result_available: false, evidence_available: false,
    }),
  })
  assert.equal(await store.restoreRun('r1'), true)
  assert.equal(store.state, 'EXECUTING')
  assert.equal(store.polling, true)
  assert.equal(calls.turns, 0)
  store.stopPolling()
  assert.equal(store.polling, false)
})

test('session mismatch is a non-retryable route error, not a successful restore', async () => {
  const { store } = loadRunStore({
    getRun: async () => state({ session_id: 'other-session' }),
  })
  assert.equal(await store.restoreRun('r1'), false)
  assert.equal(store.apiErrorStatus, 409)
})

test('restore fails closed when session_id is missing or dataset does not match', async () => {
  for (const [overrides, label] of [
    [{ session_id: null }, 'missing session'],
    [{ dataset_id: 'other-dataset' }, 'cross dataset'],
  ]) {
    const { store, calls } = loadRunStore({
      getRun: async () => state(overrides),
    })
    assert.equal(await store.restoreRun('r1'), false, label)
    assert.equal(store.apiErrorStatus, 409, label)
    assert.equal(calls.results, 0, label)
    assert.equal(calls.evidence, 0, label)
    assert.equal(store.polling, false, label)
  }
})

test('network failure keeps retryable status and does not fabricate run state', async () => {
  const { store } = loadRunStore({
    getRun: async () => {
      const error = new Error('离线')
      error.http_status = 0
      throw error
    },
  })
  assert.equal(await store.restoreRun('r1'), false)
  assert.equal(store.apiErrorStatus, 0)
  assert.equal(store.state, null)
})

test('reset during an in-flight submit cannot bind the old run to the new state', async () => {
  let releaseSubmit
  const submitGate = new Promise(resolve => { releaseSubmit = resolve })
  const { store } = loadRunStore({
    submitTurn: async () => {
      await submitGate
      return { run_id: 'r-old' }
    },
    getRun: async () => state({ run_id: 'r-old' }),
  })
  const submitting = store.submitQuestion('旧问题')
  await Promise.resolve()
  store.reset()
  releaseSubmit()
  assert.equal(await submitting, false)
  assert.equal(store.runId, null)
  assert.equal(store.question, null)
})
