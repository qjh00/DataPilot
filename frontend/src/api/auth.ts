/**
 * DP-120 认证接口封装（对齐后端 DP-118 auth API，零后端改动）。
 * 会话令牌以 HttpOnly Cookie 形式由浏览器管理，前端不持有明文令牌（SEC-013）。
 */
import axios from 'axios'
import client, { DataPilotApiError } from './client'

export interface AuthUser {
  user_id: string
  username: string
  role: string
  must_change_password: boolean
}

export async function login(username: string, password: string): Promise<AuthUser> {
  const res = await client.post('/api/v1/auth/login', { username, password })
  return res.data as AuthUser
}

export async function me(): Promise<AuthUser> {
  const res = await client.get('/api/v1/auth/me', { skipAuthHandler: true })
  return res.data as AuthUser
}

export async function changePassword(
  oldPassword: string | undefined,
  newPassword: string,
): Promise<void> {
  await client.post('/api/v1/auth/change-password', {
    old_password: oldPassword || undefined,
    new_password: newPassword,
  })
}

export async function logout(): Promise<void> {
  await client.post('/api/v1/auth/logout')
}

/**
 * DP-129 改密页专用严格 logout。
 *
 * 不复用全局 client 的认证错误拦截：logout 返回 401/403 时不能触发全局
 * 清态和跳转，否则“失败仍留在改密页重试”无法成立。这里只发同一个接口，
 * 并把后端标准错误 envelope 转成可读 DataPilotApiError。
 */
export async function logoutStrict(): Promise<void> {
  try {
    await axios.post('/api/v1/auth/logout', null, {
      timeout: 90_000,
      headers: { 'Content-Type': 'application/json' },
    })
  } catch (e) {
    if (axios.isAxiosError(e)) {
      const body = e.response?.data
      if (body?.error?.code) {
        throw new DataPilotApiError({
          code: body.error.code,
          message: body.error.message ?? '退出失败，请稍后重试',
          details: body.error.details,
          request_id: body.error.request_id,
          http_status: e.response?.status ?? 0,
        })
      }
      if (e.code === 'ECONNABORTED') {
        throw new DataPilotApiError({
          code: 'REQUEST_TIMEOUT',
          message: '退出请求超时，无法确认服务端会话是否已失效，请重试',
          http_status: 0,
        })
      }
      if (e.response) {
        throw new DataPilotApiError({
          code: 'HTTP_ERROR',
          message: `退出失败 (HTTP ${e.response.status})，请稍后重试`,
          http_status: e.response.status,
        })
      }
    }
    throw new DataPilotApiError({
      code: 'NETWORK_ERROR',
      message: '无法连接后端，退出未成功，请确认服务可用后重试',
      http_status: 0,
    })
  }
}

export { DataPilotApiError }
