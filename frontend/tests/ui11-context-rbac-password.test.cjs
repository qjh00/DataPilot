const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

const root = path.join(__dirname, '..')
const read = (relative) => fs.readFileSync(path.join(root, relative), 'utf8')

test('new question checkbox is opt-in and resets after successful submit', () => {
  const view = read('src/views/AnalysisView.vue')
  assert.match(view, /const inheritContext = ref\(false\)/)
  assert.match(view, /v-model="inheritContext"/)
  assert.match(view, /继承上一轮的时间、渠道等查询条件/)
  assert.doesNotMatch(view, /下一次提问不继承上一轮/)
  assert.match(view, /run\.submitQuestion\(questionInput\.value, inheritContext\.value\)/)
  assert.match(view, /questionInput\.value = ''[\s\S]{0,180}?inheritContext\.value = false/)

  const api = read('src/api/sessions.ts')
  assert.match(api, /inherit_context: inheritContext/)
  assert.doesNotMatch(api, /reset_context: resetContext/)
})

test('evaluation navigation and content are admin-only without request for others', () => {
  const app = read('src/App.vue')
  const evalButton = app.match(/<button[\s\S]{0,420}?@click="goEval"[\s\S]{0,80}?<\/button>/)
  assert.ok(evalButton, 'evaluation button exists')
  assert.match(evalButton[0], /v-if="auth\.user\?\.role === 'admin'"/)

  const view = read('src/views/EvaluationView.vue')
  assert.match(view, /const isAdmin = computed\(\(\) => auth\.user\?\.role === 'admin'\)/)
  assert.match(view, /v-if="!isAdmin"/)
  assert.match(view, /title="没有权限访问评估看板"/)
  assert.match(view, /onMounted\(\(\) => \{[\s\S]{0,180}?if \(isAdmin\.value\) void load\(\)/)
  assert.doesNotMatch(view, /onMounted\(load\)/)
})

test('password title has a centered independent slot and no forced wrap', () => {
  const view = read('src/views/ChangePasswordView.vue')
  assert.match(view, /\.change-pwd-header \{[\s\S]{0,240}?justify-content: center/)
  assert.match(view, /\.change-pwd-back \{[\s\S]{0,160}?position: absolute/)
  assert.match(view, /\.change-pwd-title \{[\s\S]{0,260}?text-align: center/)
  assert.match(view, /white-space: nowrap/)
  assert.match(view, /@media \(max-width: 420px\)/)
  assert.match(view, /padding: 0 64px/)
  assert.match(view, /padding: 0 52px/)
  assert.doesNotMatch(view, /compactPageTitle|title-wide|title-compact/)
  assert.match(view, /\{\{ pageTitle \}\}/)
  assert.match(view, /首次登录请修改口令/)
})
