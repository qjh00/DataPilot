/**
 * DP-122 审计查看接口封装（对齐后端 DP-119 audit API，零后端改动）。
 * 后端 GET /api/v1/audit/logs 挂 require_role(ADMIN)：非管理员 403 PERMISSION_DENIED，
 * 由调用页就地提示（不跳转，与 DP-121 同口径）；匿名 401 由全局拦截器跳转登录。
 * 只增不删不改（AR-T23）：本封装只暴露只读列表，无任何写方法。
 * detail 脱敏由后端写入侧 sanitize 保证（TC-117/118/119 已覆盖），前端只读透传不二次清洗（Q-D119-D）。
 */
import client, { DataPilotApiError } from './client'

export type AuditResult = 'success' | 'fail' | 'pending'

/** 后端出参字段白名单（DP-119 _to_item）：绝不含 password_hash/salt/token/detail_json 原文 */
export interface AuditLogItem {
  id: string
  created_at: string
  actor_user_id: string | null
  actor_username: string | null
  action: string
  target_type: string | null
  target_id: string | null
  result: AuditResult
  detail: Record<string, unknown> | null
}

export interface AuditLogListResult {
  items: AuditLogItem[]
  total: number
  limit: number
  offset: number
}

/** 筛选参数：全部可选；时间传 ISO-8601 字符串（闭区间）；limit 默认 50 */
export interface AuditLogListParams {
  created_from?: string
  created_to?: string
  actor_user_id?: string
  action?: string
  result?: AuditResult
  target_type?: string
  target_id?: string
  limit?: number
  offset?: number
}

export async function listAuditLogs(
  params: AuditLogListParams = {},
): Promise<AuditLogListResult> {
  const query: Record<string, string | number> = {}
  if (params.created_from) query.created_from = params.created_from
  if (params.created_to) query.created_to = params.created_to
  if (params.actor_user_id) query.actor_user_id = params.actor_user_id
  if (params.action) query.action = params.action
  if (params.result) query.result = params.result
  if (params.target_type) query.target_type = params.target_type
  if (params.target_id) query.target_id = params.target_id
  query.limit = params.limit ?? 50
  query.offset = params.offset ?? 0
  const res = await client.get('/api/v1/audit/logs', { params: query })
  return res.data as AuditLogListResult
}

export { DataPilotApiError }
