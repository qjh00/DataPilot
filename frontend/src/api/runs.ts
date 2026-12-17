import client from './client'

export type RunState =
  | 'CREATED'
  | 'PARSING'
  | 'GENERATING'
  | 'VALIDATING'
  | 'EXECUTING'
  | 'VERIFYING'
  | 'SUCCEEDED'
  | 'EMPTY'
  | 'REFUSED'
  | 'TIMED_OUT'
  | 'FAILED'
  | 'PENDING_CLARIFICATION'

export interface RunEvent {
  id?: number
  run_id: string
  sequence: number
  event_type: string
  from_state?: string
  to_state?: string
  message_code?: string
  payload?: Record<string, unknown>
  created_at: string
}

export interface ClarificationQuestion {
  question_id: string
  text: string
  kind: 'single_choice' | 'text' | 'multiple_choice'
  option_ids?: string[]
  options?: Array<{ id: string; label: string }>
}

export interface ClarificationView {
  schema_version: string
  missing: Array<'metric' | 'field' | 'aggregation' | 'time_range' | 'dimensions' | 'filter_value'>
  questions: ClarificationQuestion[]
}

// DP-045：FR-053 用户反馈
export type FeedbackRating = 'useful' | 'useless'
export type FeedbackReason =
  | 'metric_error'
  | 'data_error'
  | 'irrelevant'
  | 'other'
  | 'unclassified'

export interface FeedbackRecord {
  run_id: string
  rating: FeedbackRating
  reason: FeedbackReason | null
  created_at: string
  updated_at: string
}

export const FEEDBACK_REASON_LABELS: Record<string, string> = {
  metric_error: '口径错',
  data_error: '数据错',
  irrelevant: '答非所问',
  other: '其他',
  unclassified: '未分类',
}

export interface RowCountContractFields {
  row_count_semantics_version?: number | null
  matched_row_count?: number | null
  answer_total_row_count?: number | null
  answer_total_known?: boolean | null
  truncation_reason?: 'USER_LIMIT' | 'SYSTEM_LIMIT' | null
  hash_version?: number | null
  user_limit?: number | null
}

export interface RunStateResponse extends RowCountContractFields {
  run_id: string
  session_id?: string
  /** 仅会话创建者/管理员在运行详情中获得完整原问题。 */
  question?: string | null
  dataset_id: string
  state: RunState
  elapsed_ms: number | null
  row_count: number | null
  total_row_count: number | null
  truncated: boolean | null
  result_available: boolean
  evidence_available: boolean
  error: { code: string; message: string; suggestion?: string; retried?: boolean } | null
  events: RunEvent[]
  clarification_json?: ClarificationView | null
  feedback?: FeedbackRecord | null
}

export interface ResultView extends RowCountContractFields {
  columns: Array<{
    name: string
    data_type: string
    semantic?: 'time_period' | string | null
    time_grain?: 'week' | 'month' | 'quarter' | string | null
    source_field_id?: string | null
  }>
  rows: Array<unknown[]>
  row_count: number
  total_row_count: number
  truncated: boolean
  empty: boolean
  result_hash: string
  result_version: number
  elapsed_ms?: number
}

export type RunExplanationStatus = 'ready' | 'unavailable' | 'not_generated'

export interface ExplanationView {
  schema_version: string
  summary: string
  observations?: string[]
  numeric_citations?: Array<{ value: number; source: string }>
}

export interface RunExplanationResponse {
  run_id: string
  status: RunExplanationStatus
  explanation: ExplanationView | null
  programmatic_summary: string
  reason_code: string | null
}

export interface EvidenceView extends RowCountContractFields {
  run_id: string
  dataset_id: string
  dataset_name?: string
  data_version?: number
  metric_snapshot?: Record<string, unknown>
  /** DP-073：run 建立时固化的指标版本（历史 run 显示旧版本号） */
  metric_versions?: Array<{ metric_id: string; name: string; revision: number | null }> | null
  time_range?: Record<string, unknown>
  filters?: Array<Record<string, unknown>>
  dimensions?: Array<Record<string, unknown>>
  measurement?: Record<string, unknown>
  query_scope?: {
    available: boolean
    time_range?: Record<string, unknown> | null
    filters?: Array<Record<string, unknown>>
  }
  source_file?: {
    original_name: string
    sha256: string
    row_count: number
    column_count: number
  }
  executed_sql?: string
  prompt_id?: string
  prompt_version?: string
  prompt_hash?: string
  executed_at: string
  duration_ms: number | null
  row_count: number | null
  total_row_count: number | null
  truncated: boolean | null
  quality_checks?: Array<{ label: string; passed: boolean; detail?: string }>
}

export async function getRun(runId: string): Promise<RunStateResponse> {
  const res = await client.get(`/api/v1/runs/${runId}`)
  return res.data as RunStateResponse
}

export async function getRunResult(runId: string): Promise<ResultView> {
  const res = await client.get(`/api/v1/runs/${runId}/result`)
  return res.data as ResultView
}

export async function getRunEvidence(runId: string): Promise<EvidenceView> {
  const res = await client.get(`/api/v1/runs/${runId}/evidence`)
  return res.data as EvidenceView
}

/** FR-074：只读获取 AI 解读，不触发模型调用。 */
export async function getRunExplanation(runId: string): Promise<RunExplanationResponse> {
  const res = await client.get(`/api/v1/runs/${runId}/explanation`)
  return res.data as RunExplanationResponse
}

/** FR-074：生成或重试 AI 解读；已有成功结果时由后端直接复用。 */
export async function generateRunExplanation(runId: string): Promise<RunExplanationResponse> {
  const res = await client.post(`/api/v1/runs/${runId}/explanation`)
  return res.data as RunExplanationResponse
}

export async function submitFeedback(
  runId: string,
  rating: FeedbackRating,
  reason?: FeedbackReason
): Promise<FeedbackRecord> {
  const res = await client.post(`/api/v1/runs/${runId}/feedback`, {
    rating,
    ...(reason ? { reason } : {}),
  })
  return res.data as FeedbackRecord
}

// ---- 图表类型切换（FR-042，DP-064/065） ------------------------------------

export type ChartType = 'bar' | 'line'

export interface RunChartInfo {
  run_id: string
  available: boolean
  reason?: string
  chart_type?: ChartType
  default_type?: ChartType
  is_default?: boolean
  artifact_id?: string
  title?: string | null
  x_column?: string | null
  y_columns?: string[]
  result_hash?: string
  switchable?: Record<ChartType, boolean>
  reasons?: Record<ChartType, string | null>
}

export async function fetchRunChart(runId: string): Promise<RunChartInfo> {
  const res = await client.get(`/api/v1/runs/${runId}/chart`)
  return res.data as RunChartInfo
}

export async function switchRunChart(
  runId: string,
  chartType: ChartType
): Promise<RunChartInfo> {
  const res = await client.post(`/api/v1/runs/${runId}/chart`, {
    chart_type: chartType,
  })
  return res.data as RunChartInfo
}

// ---- DP-089：澄清结构化应答（FR-066 子能力 D，BR-079/080） -----------------

export interface ClarifyAnswer {
  question_id: string
  option_id: string
}

/** 结构化澄清应答：同 run 恢复重解析，前端继续轮询同一 runId。 */
export async function submitClarification(
  runId: string,
  answers: ClarifyAnswer[]
): Promise<{ run_id: string }> {
  const res = await client.post(`/api/v1/runs/${runId}/clarify`, { answers })
  return res.data as { run_id: string }
}
