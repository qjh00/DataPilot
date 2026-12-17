const test = require('node:test')
const assert = require('node:assert/strict')
const { readFileSync } = require('node:fs')
const { resolve } = require('node:path')

const root = resolve(__dirname, '..')
const read = (path) => readFileSync(resolve(root, path), 'utf8')

test('session restoration /auth/me opts out of global expired redirect', () => {
  const api = read('src/api/auth.ts')
  const client = read('src/api/client.ts')
  assert.match(api, /me\([\s\S]*?skipAuthHandler:\s*true/)
  assert.match(client, /skipAuthHandler/)
})

test('ordinary password menu targets /account/password while forced route remains', () => {
  const app = read('src/App.vue')
  const router = read('src/router/index.ts')
  assert.match(app, /\/account\/password/)
  assert.match(router, /path:\s*['"]\/account\/password['"]/)
  assert.match(router, /path:\s*['"]\/change-password['"]/)
})

test('password page distinguishes first-login and ordinary modes and displays policy', () => {
  const view = read('src/views/ChangePasswordView.vue')
  assert.match(view, /const forced/)
  assert.match(view, /v-if="!forced"/)
  assert.match(view, /至少 8 个字符且不能与当前口令相同/)
  assert.match(view, /至少 8 个字符且不能与初始口令相同/)
  assert.doesNotMatch(view, /暂未强制要求大小写字母/)
  // UI10 FR-1/2：仅普通模式可返回，首登强制改密无绕过入口。
  assert.match(view, /v-if="!forced"[^>]*>[\s\S]*?返回/)
  // 浏览器实测 router.back 在 hash 历史中可能无进展；返回必须有确定站内落点。
  assert.match(view, /function onBack[\s\S]*?router\.(?:push|replace)\(safeRedirect\(\)\)/)
  assert.doesNotMatch(view, /function onBack[\s\S]*?router\.back\(\)/)
  const authApi = read('src/api/auth.ts')
  assert.match(authApi, /old_password:\s*oldPassword\s*\|\|\s*undefined/)
})

test('admin reset action is explicitly for another user; self entry lives in user menu', () => {
  const view = read('src/views/UserManagementView.vue')
  assert.match(view, /修改他人口令/)
  assert.match(view, /管理员为其他账号设置临时口令/)
  assert.match(view, /row\.user_id !== currentUserId[\s\S]*?修改他人口令/)
  // UI10 FR-4：当前账号行不再重复提供“修改我的口令”，统一由右上角菜单进入。
  assert.doesNotMatch(view, /修改我的口令/)
  assert.match(view, /当前账号/)
  const app = read('src/App.vue')
  assert.match(app, /修改我的口令/)
})

test('aggregation options show English SQL keywords', () => {
  const view = read('src/views/MetricsView.vue')
  for (const label of [
    '求和（SUM）',
    '平均（AVG）',
    '计数（COUNT）',
    '去重计数（COUNT_DISTINCT）',
    '最小值（MIN）',
    '最大值（MAX）',
  ]) {
    assert.ok(view.includes(label), `missing ${label}`)
  }
})

test('new metric and field changes choose an available aggregation', () => {
  const view = read('src/views/MetricsView.vue')
  assert.match(view, /function onFieldChange\(\)[\s\S]*?formAggregation\.value\s*=\s*availableAggregations\.value\[0\]/)
  assert.match(view, /function openNewMetric\(\)[\s\S]*?formAggregation\.value\s*=\s*availableAggregations\.value\[0\]/)
})

test('template time label and formula emphasis have stable UI hooks', () => {
  const view = read('src/views/MetricsView.vue')
  assert.match(view, /class="template-time-field"/)
  assert.match(view, /class="formula-preview"/)
  assert.match(view, /请确认字段映射/)
})

test('upload selected-file summary and reconnect action hooks exist', () => {
  const view = read('src/components/UploadDialog.vue')
  assert.match(view, /class="selected-file-card"/)
  assert.match(view, /重新连接/)
  assert.match(view, /pollFailureCount/)
})
