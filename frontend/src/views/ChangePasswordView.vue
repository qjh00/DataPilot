<script setup lang="ts">
/**
 * DP-120 首登强制改密页（UX-T42 不可跳过）。
 * 路由守卫已保证：仅 must_change_password=true 的已登录用户可进入；
 * 本页无"跳过"入口，改密成功后才放行到工作台。
 */
import { computed, reactive, ref } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { useAuthStore } from '../stores/auth'
import { useSessionStore } from '../stores/session'
import { useRunStore } from '../stores/run'
import { DataPilotApiError } from '../api/auth'

const router = useRouter()
const route = useRoute()
const auth = useAuthStore()
const sessionStore = useSessionStore()
const runStore = useRunStore()
// 路由守卫保证：/change-password 为首登模式，/account/password 为普通主动模式。
const forced = computed(() => route.path === '/change-password')
const pageTitle = computed(() => forced.value ? '首次登录请修改口令' : '修改我的口令')

const form = reactive({ oldPassword: '', newPassword: '', confirm: '' })
const loading = ref(false)
const switching = ref(false)
const errorMsg = ref('')

function readableError(e: unknown, fallback: string): string {
  if (e instanceof DataPilotApiError) return e.message || fallback
  return fallback
}

function safeRedirect(): string {
  const r = route.query.redirect
  return typeof r === 'string' && r.startsWith('/') ? r : '/datasets'
}

function onBack() {
  // 不依赖 hash 历史中的上一条记录（实测可能无进展或回到另一改密记录）。
  // 只接受路由守卫生成的站内 redirect，否则回到数据集列表。
  void router.push(safeRedirect())
}

async function onSubmit() {
  if ((!forced.value && !form.oldPassword) || !form.newPassword) {
    errorMsg.value = forced.value ? '请填写新口令' : '请填写当前口令和新口令'
    return
  }
  if (form.newPassword.length < 8) {
    errorMsg.value = '新口令至少需要 8 个字符'
    return
  }
  if (form.newPassword !== form.confirm) {
    errorMsg.value = '两次输入的新口令不一致'
    return
  }
  loading.value = true
  errorMsg.value = ''
  try {
    await auth.changePassword(
      forced.value ? undefined : form.oldPassword,
      form.newPassword,
    )
    router.push(forced.value ? safeRedirect() : '/datasets')
  } catch (e) {
    errorMsg.value = readableError(e, '改密失败，请稍后重试')
  } finally {
    loading.value = false
  }
}

async function onLogoutAndSwitch() {
  if (switching.value || loading.value) return
  switching.value = true
  errorMsg.value = ''
  try {
    // 严格模式：只有服务端 logout 成功后才清本地认证状态并跳登录。
    await auth.logoutAndSwitchAccount()
    sessionStore.clearIdentity()
    runStore.reset()
    await router.replace('/login')
  } catch (e) {
    errorMsg.value = readableError(e, '退出失败，当前账号仍保持登录，请稍后重试')
  } finally {
    switching.value = false
  }
}
</script>

<template>
  <div class="change-pwd-page">
    <el-card class="change-pwd-card">
      <template #header>
        <div class="change-pwd-header">
          <el-button
            v-if="!forced"
            link
            class="change-pwd-back"
            aria-label="返回上一页"
            @click="onBack"
          >← 返回</el-button>
          <div class="change-pwd-title">{{ pageTitle }}</div>
          <span class="change-pwd-header-spacer" aria-hidden="true"></span>
        </div>
      </template>
      <p class="password-intro">
        {{ forced
          ? '为保障账号安全，首次登录需修改初始口令后才能使用系统。已通过初始口令登录，因此无需再次输入当前口令。'
          : '为确认是本人操作，修改我的口令需要先验证当前口令。修改成功后，其他设备上的旧会话将退出。' }}
      </p>
      <el-form label-position="top" @submit.prevent="onSubmit">
        <el-form-item v-if="!forced" label="当前口令">
          <el-input
            v-model="form.oldPassword"
            type="password"
            show-password
            placeholder="请输入当前口令"
            autocomplete="current-password"
          />
        </el-form-item>
        <el-form-item label="新口令">
          <el-input
            v-model="form.newPassword"
            type="password"
            show-password
            placeholder="请输入新口令"
            autocomplete="new-password"
            @keyup.enter="onSubmit"
          />
          <div class="password-policy">
            {{ forced
              ? '至少 8 个字符且不能与初始口令相同'
              : '至少 8 个字符且不能与当前口令相同' }}
          </div>
        </el-form-item>
        <el-form-item label="确认新口令">
          <el-input
            v-model="form.confirm"
            type="password"
            show-password
            placeholder="请再次输入新口令"
            autocomplete="new-password"
            @keyup.enter="onSubmit"
          />
        </el-form-item>
        <el-alert
          v-if="errorMsg"
          type="error"
          :closable="false"
          style="margin-bottom: 12px"
        >
          {{ errorMsg }}
        </el-alert>
        <el-button
          type="primary"
          :loading="loading"
          :disabled="switching"
          style="width: 100%"
          @click="onSubmit"
        >
          {{ forced ? '确认修改并进入系统' : '确认修改' }}
        </el-button>
        <el-button
          v-if="forced"
          plain
          :loading="switching"
          :disabled="loading"
          style="width: 100%; margin-top: 10px; margin-left: 0"
          @click="onLogoutAndSwitch"
        >
          退出并切换账号
        </el-button>
      </el-form>
    </el-card>
  </div>
</template>

<style scoped>
.change-pwd-page {
  min-height: calc(100vh - 120px);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
}
.change-pwd-card {
  width: 100%;
  max-width: 420px;
}
.change-pwd-header {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 32px;
}
.change-pwd-back {
  position: absolute;
  left: 0;
  top: 50%;
  z-index: 1;
  transform: translateY(-50%);
}
.change-pwd-header-spacer { display: none; }
.change-pwd-title {
  min-width: 0;
  /* 为左右绝对定位的返回按钮让出空间，避免标题文字与其矩形相交。 */
  padding: 0 64px;
  font-size: 18px;
  font-weight: 600;
  line-height: 1.4;
  text-align: center;
  white-space: nowrap;
}
@media (max-width: 420px) {
  .change-pwd-page { padding: 12px; }
  .change-pwd-title {
    padding: 0 52px;
    font-size: 16px;
  }
}
.password-intro {
  margin: 0 0 18px;
  color: var(--el-text-color-secondary);
  font-size: 13px;
  line-height: 1.65;
}
.password-policy {
  width: 100%;
  margin-top: 4px;
  color: var(--el-text-color-secondary);
  font-size: 12px;
  line-height: 1.55;
}
</style>
