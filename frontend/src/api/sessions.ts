import client from './client'

export interface CreateSessionResponse {
  session_id: string
  dataset_id: string
  status: string
}

export interface SessionSummary {
  session_id: string
  dataset_id: string
  dataset_name?: string
  status: string
  first_question?: string
  turn_count?: number
  created_at: string
  updated_at?: string
}

export interface SessionListResponse {
  total: number
  limit: number
  offset: number
  items: SessionSummary[]
}

export async function listSessions(params: {
  dataset_id?: string
  limit?: number
  offset?: number
} = {}): Promise<SessionListResponse> {
  const res = await client.get('/api/v1/sessions', { params })
  return res.data as SessionListResponse
}

export async function createSession(datasetId: string): Promise<CreateSessionResponse> {
  const res = await client.post('/api/v1/sessions', { dataset_id: datasetId })
  return res.data
}

export async function getSession(sessionId: string): Promise<SessionSummary> {
  const res = await client.get(`/api/v1/sessions/${sessionId}`)
  return res.data
}

/**
 * 提交一个问题 → 返回 run_id
 * 后端同步执行编排，但前端仍然轮询 run 状态（因为同步执行时间不可控）。
 * 幂等：相同 client_turn_id 重提交返回相同 run_id。
 */
export async function submitTurn(
  sessionId: string,
  question: string,
  clientTurnId: string,
  inheritContext = false,
): Promise<{ run_id: string; is_new?: boolean }> {
  const res = await client.post(`/api/v1/sessions/${sessionId}/turns`, {
    question,
    client_turn_id: clientTurnId,
    inherit_context: inheritContext,
  })
  // 202 Accepted 或幂等 200
  if (res.status === 202) {
    return { run_id: (res.data as { run_id: string }).run_id, is_new: true }
  }
  return { run_id: (res.data as { run_id: string }).run_id, is_new: false }
}

export async function switchSession(
  sessionId: string, datasetId: string,
): Promise<{ id: string; dataset_id: string; status: string }> {
  const res = await client.post(`/api/v1/sessions/${sessionId}/switch`, {
    dataset_id: datasetId,
  })
  return res.data as { id: string; dataset_id: string; status: string }
}

// ---------------------------------------------------------------------------
// DP-088：会话历史（FR-066 子能力 B，脱敏：无 SQL/意图/错误明细）
// ---------------------------------------------------------------------------

export interface TurnRunSummary {
  run_id: string
  state: string
  row_count: number | null
  total_row_count: number | null
  truncated: boolean | null
  /** EX-066：结果产物缺失时为 false */
  result_available: boolean
  evidence_available: boolean
  error_code: string | null
}

export interface TurnItem {
  turn_id: string
  sequence: number
  question: string
  created_at: string
  run: TurnRunSummary | null
}

export interface TurnListResponse {
  session_id: string
  total: number
  limit: number
  offset: number
  items: TurnItem[]
}

export async function listTurns(
  sessionId: string, limit = 50, offset = 0,
): Promise<TurnListResponse> {
  const res = await client.get(`/api/v1/sessions/${sessionId}/turns`, {
    params: { limit, offset },
  })
  return res.data as TurnListResponse
}

// ---------------------------------------------------------------------------
// DP-056 会话数据范围（UI-C13 / FR-063）
// ---------------------------------------------------------------------------

export interface SessionScopeJoined {
  dataset_id: string
  relation_id: string
}

export interface SessionScope {
  session_id: string
  primary_dataset_id: string
  joined: SessionScopeJoined[]
  dataset_ids: string[]
}

/** 查询会话数据范围；未登记时后端返回主数据集单数据集口径（joined 为空）。 */
export async function getSessionScope(sessionId: string): Promise<SessionScope> {
  const res = await client.get(`/api/v1/sessions/${sessionId}/scope`)
  return res.data as SessionScope
}

/**
 * 登记会话数据范围（整单替换）。
 * 错误码：422 SCOPE_INVALID / SCOPE_LIMIT_EXCEEDED、409 SCOPE_LOCKED、404。
 */
export async function replaceSessionScope(
  sessionId: string,
  body: { primary_dataset_id: string; joined: SessionScopeJoined[] },
): Promise<SessionScope> {
  const res = await client.put(`/api/v1/sessions/${sessionId}/scope`, body)
  return res.data as SessionScope
}
