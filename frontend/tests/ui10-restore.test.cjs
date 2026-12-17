const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

const root = path.join(__dirname, '..')

function read(relative) {
  return fs.readFileSync(path.join(root, relative), 'utf8')
}

test('restoreRun binds existing id, reads state and only polls non-terminal runs', () => {
  const store = read('src/stores/run.ts')
  assert.match(store, /async function restoreRun\(rid: string/)
  assert.match(store, /const ok = await pollOnce\(\)/)
  assert.match(store, /if \(!isTerminal\.value\) startPolling\(\)/)
  assert.match(store, /if \(resp\.state === 'PENDING_CLARIFICATION'/)
  assert.match(store, /if \(runId\.value !== rid\) return false/)
  // 恢复路径不得调用提交 turn 或澄清 API。
  const restore = store.slice(store.indexOf('async function restoreRun'), store.indexOf('async function submitClarification'))
  assert.doesNotMatch(restore, /apiSubmitTurn|apiSubmitClarification/)
})

test('analysis page restores dataset/session/run before creating any new session', () => {
  const view = read('src/views/AnalysisView.vue')
  assert.match(view, /async function restoreFromRoute/)
  assert.match(view, /sess\.resumeSession\(parsed\.sessionId!/)
  assert.match(view, /run\.restoreRun\(parsed\.runId/)
  assert.match(view, /history\.value = await listTurns/)
  assert.match(view, /if \(!restored && !parsed\.sessionId && !parsed\.runId\)/)
  assert.match(view, /await run\.restoreRun\(parsed\.runId, null\)/)
  assert.match(view, /run\.apiErrorStatus/)
  assert.match(view, /async function resumeHistoricalSession\(item: SessionSummary\)[\s\S]*?await sess\.resumeSession\(item\.session_id\)/)
  assert.match(view, /inheritContext\.value = false/)
  assert.match(view, /parseAnalysisRoute/)
})

test('route only carries ids and no browser result persistence is introduced', () => {
  const view = read('src/views/AnalysisView.vue')
  assert.doesNotMatch(view, /localStorage\.setItem|sessionStorage\.setItem/)
  assert.match(view, /buildAnalysisQuery\(/)
  assert.match(view, /syncAnalysisRoute\(\{ sessionId: sid, runId: run\.runId \}\)/)
})
