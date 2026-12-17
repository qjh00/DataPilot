/**
 * DP-082：评估看板 API 客户端（FR-065）。
 * GET /api/v1/evaluations/dashboard：只读聚合看板（运行质量 + 反馈 + AI 评估登记）。
 * AI 链路零改动：本模块只读统计，不触发任何模型调用。
 */
import client from './client'

export interface RunGroups {
  succeeded: number
  refused: number
  pending_clarification: number
  failed: number
  in_progress: number
  other: number
}

export interface RunStats {
  groups: RunGroups
  total: number
  terminal: number
  success_rate: number | null
  duration_ms: { avg: number | null; max: number | null }
  error_codes: Record<string, number>
  truncated_rate: number | null
  prompt_versions: Array<{ prompt_id: string; version: string; count: number }>
  with_retry: number
}

export interface FeedbackStats {
  coverage_rate: number | null
  useful: number
  useless: number
  useful_rate: number | null
  reasons: Record<string, number>
}

export interface EvalSummaryView {
  eval_run_id: string
  generated_at: string
  prompt: { prompt_id: string; version: string; sha256_prefix: string }
  model_id: string
  test_set: string
  total_cases: number
  match_count: number
  overall_match_rate: number
  struct_failure_count: number
  refusal: { total: number; match: number }
  token_total: number | null
  elapsed_total_ms: number | null
  imported_at: string
  thresholds: { struct: number; refusal: number; overall: number }
  pass: boolean
}

export interface DashboardResponse {
  range: { start: string | null; end: string | null }
  generated_at: string
  run_stats: RunStats
  feedback_stats: FeedbackStats
  eval_summary: { latest: EvalSummaryView | null; history_count: number }
}

export async function fetchDashboard(
  start?: string,
  end?: string,
): Promise<DashboardResponse> {
  const params: Record<string, string> = {}
  if (start) params.start = start
  if (end) params.end = end
  const res = await client.get('/api/v1/evaluations/dashboard', { params })
  return res.data as DashboardResponse
}
