<script setup lang="ts">
import { onMounted, ref, computed } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useAuthStore } from '../stores/auth'
import {
  listUsers,
  createUser,
  updateUserRole,
  disableUser,
  enableUser,
  resetUserPassword,
  type UserRow,
  type UserRole,
} from '../api/users'
import { DataPilotApiError } from '../api/client'
import { formatBeijingDateTime } from '../utils/dateTime'

const auth = useAuthStore()
/** 当前登录用户 id（用于隐藏"改自己角色/停用自己"等操作，后端 SELF_MANAGEMENT_FORBIDDEN 兜底） */
const currentUserId = computed(() => auth.user?.user_id ?? '')

const loading = ref(false)
const users = ref<UserRow[]>([])
const loadError = ref('')
/** 列表级 403：当前用户非管理员却直访了 /users（TC-121-06），就地提示不跳转 */
const noPermission = ref(false)

const roleOptions: { label: string; value: UserRole }[] = [
  { label: '管理员', value: 'admin' },
  { label: '分析师', value: 'analyst' },
  { label: '只读用户', value: 'viewer' },
]
const roleLabel = (r: string): string =>
  roleOptions.find((o) => o.value === r)?.label ?? r

/** 与后端 USERNAME_PATTERN 一致：3~32 位字母/数字/_/./-（BR-3 前端预校验，减少无效请求） */
const USERNAME_RE = /^[A-Za-z0-9_.\-]{3,32}$/

// ---- 列表加载 ----
async function load() {
  loading.value = true
  loadError.value = ''
  noPermission.value = false
  try {
    users.value = await listUsers()
  } catch (e) {
    if (e instanceof DataPilotApiError && e.http_status === 403) {
      noPermission.value = true
    } else {
      loadError.value = e instanceof Error ? e.message : '加载失败'
    }
  } finally {
    loading.value = false
  }
}

/** 操作类错误统一提示：403 用固定文案，其余透传后端 message（如"用户名已存在""至少保留一个管理员"） */
function showError(e: unknown) {
  if (e instanceof DataPilotApiError && e.http_status === 403) {
    ElMessage.error('没有权限执行该操作，如需权限请联系管理员')
  } else {
    ElMessage.error(e instanceof Error ? e.message : '操作失败')
  }
}

// ---- 创建账号 ----
const createVisible = ref(false)
const creating = ref(false)
const createForm = ref({ username: '', password: '', role: 'viewer' as UserRole })

function resetCreateForm() {
  createForm.value = { username: '', password: '', role: 'viewer' }
}
async function submitCreate() {
  const f = createForm.value
  const name = f.username.trim()
  if (!name) return ElMessage.warning('请输入用户名')
  if (!USERNAME_RE.test(name))
    return ElMessage.warning('用户名需 3~32 位字母/数字/下划线/点/短横线')
  if (f.password.length < 8) return ElMessage.warning('口令至少 8 个字符')
  creating.value = true
  try {
    await createUser({
      username: name,
      password: f.password,
      role: f.role,
    })
    ElMessage.success('账号已创建，对方首次登录须修改口令')
    createVisible.value = false
    await load()
  } catch (e) {
    showError(e)
  } finally {
    creating.value = false
  }
}

// ---- 改角色（v-model 先改本地显示，确认后提交；取消/失败 load 恢复） ----
async function onChangeRole(row: UserRow) {
  const newRole = row.role
  try {
    await ElMessageBox.confirm(
      `确定将「${row.username}」的角色改为「${roleLabel(newRole)}」吗？`,
      '修改角色',
      { type: 'warning', confirmButtonText: '确定修改', cancelButtonText: '取消' },
    )
  } catch {
    await load()
    return
  }
  try {
    const updated = await updateUserRole(row.user_id, newRole)
    const idx = users.value.findIndex((u) => u.user_id === row.user_id)
    if (idx >= 0) users.value[idx] = updated
    ElMessage.success('角色已更新')
  } catch (e) {
    showError(e)
    await load()
  }
}

// ---- 停用 / 启用 ----
async function onDisable(row: UserRow) {
  try {
    await ElMessageBox.confirm(
      `确定停用账号「${row.username}」吗？停用后：\n` +
        '· 该账号的所有会话立即失效，无法继续使用\n' +
        '· 其名下运行中的任务将被终止\n' +
        '· 名下数据保留，由管理员接管\n' +
        '· 历史操作审计记录保留',
      '停用账号',
      {
        type: 'warning',
        confirmButtonText: '确认停用',
        cancelButtonText: '取消',
      },
    )
  } catch {
    return
  }
  try {
    const updated = await disableUser(row.user_id)
    const idx = users.value.findIndex((u) => u.user_id === row.user_id)
    if (idx >= 0) users.value[idx] = updated
    ElMessage.success('账号已停用')
  } catch (e) {
    showError(e)
  }
}

async function onEnable(row: UserRow) {
  try {
    const updated = await enableUser(row.user_id)
    const idx = users.value.findIndex((u) => u.user_id === row.user_id)
    if (idx >= 0) users.value[idx] = updated
    ElMessage.success('账号已启用')
  } catch (e) {
    showError(e)
  }
}

// ---- 重置口令 ----
const resetVisible = ref(false)
const resetting = ref(false)
const resetTarget = ref<UserRow | null>(null)
const resetForm = ref({ newPassword: '', confirm: '' })

function openReset(row: UserRow) {
  resetTarget.value = row
  resetForm.value = { newPassword: '', confirm: '' }
  resetVisible.value = true
}

async function submitReset() {
  const target = resetTarget.value
  if (!target) return
  if (resetForm.value.newPassword.length < 8)
    return ElMessage.warning('新口令至少 8 个字符')
  if (resetForm.value.newPassword !== resetForm.value.confirm)
    return ElMessage.warning('两次输入的口令不一致')
  resetting.value = true
  try {
    await resetUserPassword(target.user_id, resetForm.value.newPassword)
    ElMessage.success('已修改他人口令；对方下次登录须修改口令，其现有会话已失效')
    resetVisible.value = false
  } catch (e) {
    showError(e)
  } finally {
    resetting.value = false
  }
}

function fmtTime(s: string): string {
  return formatBeijingDateTime(s)
}

onMounted(load)
</script>

<template>
  <div class="user-mgmt">
    <div class="page-head">
      <h2>账号管理</h2>
      <el-button
        v-if="!noPermission"
        type="primary"
        @click="createVisible = true; resetCreateForm()"
      >
        + 创建账号
      </el-button>
    </div>

    <el-alert
      v-if="noPermission"
      type="error"
      :closable="false"
      show-icon
      title="没有权限访问账号管理"
      description="该功能仅管理员可用。如需权限请联系管理员。"
    />

    <div v-else-if="loadError" class="state-box">
      <p>{{ loadError }}</p>
      <el-button @click="load">重试</el-button>
    </div>

    <el-table
      v-else
      v-loading="loading"
      :data="users"
      empty-text="暂无账号"
      style="width: 100%"
    >
      <el-table-column prop="username" label="用户名" min-width="160" />
      <el-table-column label="角色" min-width="120">
        <template #default="{ row }">
          <el-tag
            :type="row.role === 'admin' ? 'danger' : row.role === 'analyst' ? 'primary' : 'info'"
            effect="plain"
          >
            {{ roleLabel(row.role) }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="状态" min-width="100">
        <template #default="{ row }">
          <el-tag :type="row.status === 'active' ? 'success' : 'info'">
            {{ row.status === 'active' ? '启用' : '停用' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="创建时间" min-width="180">
        <template #default="{ row }">{{ fmtTime(row.created_at) }}</template>
      </el-table-column>
      <el-table-column label="操作" min-width="360" fixed="right">
        <template #default="{ row }">
          <div class="row-actions">
            <el-select
              v-if="row.user_id !== currentUserId"
              v-model="row.role"
              size="small"
              style="width: 120px"
              @change="onChangeRole(row)"
            >
              <el-option
                v-for="o in roleOptions"
                :key="o.value"
                :label="o.label"
                :value="o.value"
              />
            </el-select>
            <el-button
              v-if="row.user_id !== currentUserId && row.status === 'active'"
              size="small"
              type="warning"
              @click="onDisable(row)"
            >
              停用
            </el-button>
            <el-button
              v-else-if="row.user_id !== currentUserId && row.status === 'disabled'"
              size="small"
              type="success"
              @click="onEnable(row)"
            >
              启用
            </el-button>
            <span v-if="row.user_id === currentUserId" class="current-account-label">
              当前账号
            </span>
            <el-button
              v-else
              size="small"
              @click="openReset(row)"
            >
              修改他人口令
            </el-button>
          </div>
        </template>
      </el-table-column>
    </el-table>

    <!-- 创建账号弹窗 -->
    <el-dialog
      v-model="createVisible"
      title="创建账号"
      width="480px"
      @closed="resetCreateForm"
    >
      <el-form label-width="90px">
        <el-form-item label="用户名">
          <el-input
            v-model="createForm.username"
            placeholder="3~32 位字母/数字/_/./-"
            maxlength="32"
          />
        </el-form-item>
        <el-form-item label="初始口令">
          <el-input
            v-model="createForm.password"
            type="password"
            show-password
            placeholder="至少 8 个字符"
          />
        </el-form-item>
        <el-form-item label="角色">
          <el-select v-model="createForm.role" style="width: 100%">
            <el-option
              v-for="o in roleOptions"
              :key="o.value"
              :label="o.label"
              :value="o.value"
            />
          </el-select>
        </el-form-item>
        <el-alert
          type="info"
          :closable="false"
          show-icon
          title="对方首次登录时将被强制修改口令"
        />
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="creating" @click="submitCreate">创建</el-button>
      </template>
    </el-dialog>

    <!-- 管理员修改他人口令弹窗 -->
    <el-dialog v-model="resetVisible" title="修改他人口令" width="480px">
      <p v-if="resetTarget">为账号「{{ resetTarget.username }}」设置临时新口令：</p>
      <p class="reset-scope-hint">管理员为其他账号设置临时口令；不需要知道对方当前口令。</p>
      <el-form label-width="90px">
        <el-form-item label="新口令">
          <el-input
            v-model="resetForm.newPassword"
            type="password"
            show-password
            placeholder="至少 8 个字符"
          />
        </el-form-item>
        <el-form-item label="确认口令">
          <el-input
            v-model="resetForm.confirm"
            type="password"
            show-password
            placeholder="再次输入"
          />
        </el-form-item>
        <el-alert
          type="warning"
          :closable="false"
          show-icon
          title="修改后对方下次登录须再次修改口令，且其现有会话将失效；新口令至少 8 个字符"
        />
      </el-form>
      <template #footer>
        <el-button @click="resetVisible = false">取消</el-button>
        <el-button type="primary" :loading="resetting" @click="submitReset">
          确认修改他人口令
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.user-mgmt {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.page-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.page-head h2 {
  margin: 0;
  font-size: 18px;
  color: #1f2d3d;
}
.state-box {
  padding: 40px;
  text-align: center;
  color: #909399;
}
.row-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.current-account-label {
  color: var(--el-text-color-secondary);
  font-size: 13px;
  padding: 0 4px;
}
.reset-scope-hint {
  margin: -6px 0 18px;
  color: var(--el-text-color-secondary);
  font-size: 13px;
  line-height: 1.6;
}
</style>
