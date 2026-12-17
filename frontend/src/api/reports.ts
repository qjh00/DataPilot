/**
 * DP-111：周报/月报 API 客户端（FR-068）。
 * - GET  /api/v1/reports/slots           槽位预检（匹配状态实时标注）
 * - POST /api/v1/reports                 同步生成报告（前端 150s 超时 > 后端模型 90s，DEC-20261210-85）
 * - GET  /api/v1/reports                 历史列表
 * - GET  /api/v1/reports/{id}            详情
 * - 下载走直链（FileResponse 自带 Content-Disposition），不经过 axios
 */
import client from './client'

export type PeriodType = 'week' | 'month'
export type ReportStatus = 'GENERATING' | 'SUCCEEDED' | 'EMPTY' | 'FAILED'

// ---------------------------------------------------------------------------
// 槽位预检
// ---------------------------------------------------------------------------

export interface SlotFieldMapping {
  role_id: string
  field_id: string
  field_name: string
}

export interface ReportSlotPrecheck {
  slot_id: string
  name: string
  kind: 'simple' | 'ratio'
  matched: boolean
  missing_roles: string[]
  field_mapping: SlotFieldMapping[]
}

export interface DateFieldCandidate {
  id: string
  name: string
}

export interface SlotsPrecheckResponse {
  dataset_id: string
  date_fields: DateFieldCandidate[]
  slots: ReportSlotPrecheck[]
}

export async function precheckSlots(datasetId: string): Promise<SlotsPrecheckResponse> {
  const res = await client.get('/api/v1/reports/slots', { params: { dataset_id: datasetId } })
  return res.data as SlotsPrecheckResponse
}

// ---------------------------------------------------------------------------
// 报告详情 / 列表
// ---------------------------------------------------------------------------

export interface SlotQueryEvidence {
  period: string
  part: string
  sql: string
  params: unknown[]
  result_hash: string
}

export interface ReportSlotValue {
  slot_id: string
  name: string
  kind: 'simple' | 'ratio'
  status: 'ok' | 'query_failed'
  formula: string
  current: number | null
  previous: number | null
  change: number | null
  // 旧报告快照无此字段（slots_json 快照即当时口径，不回填）
  scale?: number
  queries: SlotQueryEvidence[]
  error_type: string | null
}

export interface ReportSection {
  slot_id: string
  text: string
  source: 'model' | 'template'
  degrade_reason: string | null
}

export interface ReportArtifact {
  id: string
  kind: 'markdown' | 'csv' | 'chart_png'
  relative_path: string
  sha256: string
}

export interface ReportDetail {
  report_id: string
  dataset_id: string
  data_version: number
  period_type: PeriodType
  period_start: string
  period_end: string
  time_field_id: string
  status: ReportStatus
  slots: ReportSlotValue[]
  sections: ReportSection[]
  warnings: string[]
  artifacts: ReportArtifact[]
  report_hash: string
  prompt_id: string | null
  prompt_version: string | null
  prompt_hash: string | null
  created_at: string
  completed_at: string | null
  duration_ms: number | null
  error_code: string | null
  error_detail: string | null
}

export interface ReportListItem {
  report_id: string
  dataset_id: string
  period_type: PeriodType
  period_start: string
  period_end: string
  status: ReportStatus
  report_hash: string
  created_at: string
  completed_at: string | null
  error_code: string | null
  error_detail: string | null
}

export interface ReportCreateBody {
  dataset_id: string
  period_type: PeriodType
  period_start?: string
  period_end?: string
  time_field_id?: string
  slot_ids?: string[]
}

export async function createReport(body: ReportCreateBody): Promise<ReportDetail> {
  // 同步生成：后端模型解读 90s + 查询组装，前端超时放宽到 150s（DEC-20261210-85）
  const res = await client.post('/api/v1/reports', body, { timeout: 150_000 })
  return res.data as ReportDetail
}

export async function listReports(
  datasetId?: string, limit = 20, offset = 0,
): Promise<{ total: number; items: ReportListItem[] }> {
  const res = await client.get('/api/v1/reports', {
    params: { dataset_id: datasetId, limit, offset },
  })
  return res.data as { total: number; items: ReportListItem[] }
}

export async function getReport(reportId: string): Promise<ReportDetail> {
  const res = await client.get(`/api/v1/reports/${reportId}`)
  return res.data as ReportDetail
}

export function artifactDownloadUrl(reportId: string, artifactId: string): string {
  return `/api/v1/reports/${reportId}/artifacts/${artifactId}/download`
}
