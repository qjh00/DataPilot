<script setup lang="ts">
/**
 * DP-120 P-00 登录页（UX-T40/T41）。
 * - 失败统一显示后端 message（后端已保证不暴露账号存在性，EX-046）
 * - AUTH_LOCKED 取 details.retry_after_seconds 显示剩余分钟（UX-T41）
 * - query.reason=expired 时顶部提示"登录已过期"（EX-047 全局引导落地）
 */
import { reactive, ref } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { useAuthStore } from '../stores/auth'
import { DataPilotApiError } from '../api/auth'

const router = useRouter()
const route = useRoute()
const auth = useAuthStore()

const form = reactive({ username: '', password: '' })
const loading = ref(false)
const errorMsg = ref('')
const expired = route.query.reason === 'expired'

function safeRedirect(): string {
  const r = route.query.redirect
  return typeof r === 'string' && r.startsWith('/') ? r : '/datasets'
}

async function onSubmit() {
  if (!form.username || !form.password) {
    errorMsg.value = '请输入账号和口令'
    return
  }
  loading.value = true
  errorMsg.value = ''
  try {
    const user = await auth.login(form.username, form.password)
    if (user.must_change_password) {
      router.push('/change-password')
    } else {
      router.push(safeRedirect())
    }
  } catch (e) {
    if (e instanceof DataPilotApiError) {
      if (e.code === 'AUTH_LOCKED') {
        const secs = Number(e.details?.retry_after_seconds)
        const mins = Number.isFinite(secs) ? Math.max(1, Math.ceil(secs / 60)) : null
        errorMsg.value = mins
          ? `账号已锁定，请 ${mins} 分钟后重试`
          : '账号已锁定，请稍后重试'
      } else {
        errorMsg.value = e.message || '登录失败'
      }
    } else {
      errorMsg.value = '登录失败，请稍后重试'
    }
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="login-page">
    <el-card class="login-card">
      <template #header>
        <div class="login-title">DataPilot 登录</div>
      </template>
      <el-alert
        v-if="expired"
        type="warning"
        :closable="false"
        show-icon
        style="margin-bottom: 16px"
      >
        登录已过期，请重新登录
      </el-alert>
      <el-form label-position="top" @submit.prevent="onSubmit">
        <el-form-item label="账号">
          <el-input
            v-model="form.username"
            placeholder="请输入账号"
            autocomplete="username"
          />
        </el-form-item>
        <el-form-item label="口令">
          <el-input
            v-model="form.password"
            type="password"
            show-password
            placeholder="请输入口令"
            autocomplete="current-password"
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
          style="width: 100%"
          @click="onSubmit"
        >
          登 录
        </el-button>
      </el-form>
    </el-card>
  </div>
</template>

<style scoped>
.login-page {
  min-height: calc(100vh - 120px);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
}
.login-card {
  width: 100%;
  max-width: 380px;
}
.login-title {
  font-size: 18px;
  font-weight: 600;
  text-align: center;
}
</style>
