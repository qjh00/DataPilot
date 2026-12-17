import client from './client'
import type { RowCountContractFields } from './runs'

export interface ExportResult extends RowCountContractFields {
  csv_artifact_id: string | null
  markdown_artifact_id: string | null
  png_artifact_id: string | null
  result_hash: string
  row_count: number
  total_row_count: number
  truncated: boolean
}

/** 触发导出，返回三个 artifact IDs。下载用 GET /api/v1/artifacts/{id}。 */
export async function triggerExport(runId: string): Promise<ExportResult> {
  const res = await client.post(`/api/v1/runs/${runId}/exports`)
  return res.data as ExportResult
}

// ---------------------------------------------------------------------------
// DP-076（FR-054）审计导出
// ---------------------------------------------------------------------------

export interface AuditExportResult {
  json_file: string
  csv_file: string
  run_count: number
  metric_revision_count: number
  range: { start: string; end: string }
}

/** 按 [start, end] 闭区间导出审计双文件（JSON + CSV）。 */
export async function createAuditExport(start: string, end: string): Promise<AuditExportResult> {
  const res = await client.post('/api/v1/audit-exports', { start, end })
  return res.data as AuditExportResult
}

/** 审计文件下载地址（GET /api/v1/audit-exports/{filename}）。 */
export function auditDownloadUrl(filename: string): string {
  return `/api/v1/audit-exports/${encodeURIComponent(filename)}`
}
