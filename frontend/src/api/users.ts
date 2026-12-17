/**
 * DP-121 账号管理接口封装（对齐后端 DP-118 users API，零后端改动）。
 * 全部接口后端 require_role(ADMIN)：非管理员 403，由调用页就地提示（不跳转，Q-D120-C 同口径）。
 * 安全边界（角色校验/自我保护/最后管理员保护/口令策略）全部由后端确定性程序承担，
 * 前端只做体验层提示，不重复实现安全规则，避免逻辑漂移。
 */
import client, { DataPilotApiError } from './client'

export type UserRole = 'admin' | 'analyst' | 'viewer'
export type UserStatus = 'active' | 'disabled'

/** 后端 _USER_PUBLIC_COLUMNS 对齐：绝不含 password_hash/salt/token（出境字段白名单） */
export interface UserRow {
  user_id: string
  username: string
  role: UserRole
  status: UserStatus
  must_change_password: boolean
  created_at: string
  updated_at: string
}

export async function listUsers(): Promise<UserRow[]> {
  const res = await client.get('/api/v1/users')
  return (res.data as { users: UserRow[] }).users
}

export async function createUser(input: {
  username: string
  password: string
  role: UserRole
}): Promise<UserRow> {
  const res = await client.post('/api/v1/users', input)
  return res.data as UserRow
}

export async function updateUserRole(user_id: string, role: UserRole): Promise<UserRow> {
  const res = await client.patch(`/api/v1/users/${user_id}`, { role })
  return res.data as UserRow
}

export async function disableUser(user_id: string): Promise<UserRow> {
  const res = await client.post(`/api/v1/users/${user_id}/disable`)
  return res.data as UserRow
}

export async function enableUser(user_id: string): Promise<UserRow> {
  const res = await client.post(`/api/v1/users/${user_id}/enable`)
  return res.data as UserRow
}

/** 后端返回 204 空体；副作用：must_change=1 + 吊销该账号全部会话（SEC-013） */
export async function resetUserPassword(user_id: string, newPassword: string): Promise<void> {
  await client.post(`/api/v1/users/${user_id}/reset-password`, { new_password: newPassword })
}

export { DataPilotApiError }
