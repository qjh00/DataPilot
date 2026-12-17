/**
 * DP-120 认证 store：登录态、用户信息、会话恢复、登出、改密。
 * 不把令牌存 localStorage（HttpOnly Cookie 由浏览器管理，前端无 token 明文，SEC-013）。
 */
import { defineStore } from 'pinia'
import { ref } from 'vue'
import {
  login as apiLogin,
  me as apiMe,
  changePassword as apiChangePassword,
  logout as apiLogout,
  logoutStrict as apiLogoutStrict,
  type AuthUser,
} from '../api/auth'

export const useAuthStore = defineStore('auth', () => {
  const user = ref<AuthUser | null>(null)
  /** 是否已尝试过恢复会话（应用启动 /auth/me 只跑一次） */
  const initialized = ref(false)
  /** 会话类 401 刚发生（由 client 拦截器置位），守卫据此带 reason=expired 跳转 */
  const sessionExpired = ref(false)

  async function fetchMe(): Promise<AuthUser | null> {
    if (initialized.value) return user.value
    try {
      user.value = await apiMe()
    } catch {
      user.value = null
    } finally {
      initialized.value = true
    }
    return user.value
  }

  async function login(username: string, password: string): Promise<AuthUser> {
    const u = await apiLogin(username, password)
    user.value = u
    initialized.value = true
    sessionExpired.value = false
    return u
  }

  async function changePassword(
    oldPassword: string | undefined,
    newPassword: string,
  ): Promise<void> {
    await apiChangePassword(oldPassword, newPassword)
    // 后端已签发新会话并吊销旧会话（Q-D118-B A），本地标记已改密，无缝继续
    if (user.value) {
      user.value = { ...user.value, must_change_password: false }
    }
  }

  async function logout(): Promise<void> {
    try {
      await apiLogout()
    } catch {
      // 普通顶部菜单：会话可能已失效，仍清空本地态（保持既有容错行为）。
    }
    user.value = null
    sessionExpired.value = false
  }

  /** DP-129 改密页换号：服务端未确认 logout 成功时保留本地会话与页面。 */
  async function logoutAndSwitchAccount(): Promise<void> {
    await apiLogoutStrict()
    user.value = null
    initialized.value = true
    sessionExpired.value = false
  }

  /** 全局引导（401 会话过期 / 403 停用）时清空本地登录态；expired=true 置位过期标志 */
  function clear(expired: boolean = false): void {
    user.value = null
    if (expired) sessionExpired.value = true
  }

  return {
    user,
    initialized,
    sessionExpired,
    fetchMe,
    login,
    changePassword,
    logout,
    logoutAndSwitchAccount,
    clear,
  }
})
