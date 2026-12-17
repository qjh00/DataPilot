const test = require('node:test')
const assert = require('node:assert/strict')
const { readFileSync } = require('node:fs')
const { resolve } = require('node:path')

const root = resolve(__dirname, '..')

test('unknown paths have a catch-all not-found route', () => {
  const router = readFileSync(resolve(root, 'src/router/index.ts'), 'utf8')
  assert.match(router, /path:\s*['"]\/:pathMatch\(\.\*\)\*['"]/)
  assert.match(router, /name:\s*['"]NotFound['"]/)
})

test('analyst role tag uses a valid Element Plus type', () => {
  const view = readFileSync(resolve(root, 'src/views/UserManagementView.vue'), 'utf8')
  const tagBinding = view.match(/:type="row\.role[^"]+"/)
  assert.ok(tagBinding, 'role tag type binding should exist')
  assert.match(tagBinding[0], /analyst['"]\s*\?\s*['"]primary['"]/)
  assert.doesNotMatch(tagBinding[0], /analyst['"]\s*\?\s*''/)
})
