import client from './client'

export interface MetricDefinitionPayload {
  version: 'v1'
  field_id: string
  aggregation: 'sum' | 'avg' | 'count' | 'count_distinct' | 'min' | 'max'
}

export interface RatioPartPayload {
  field_id: string
  aggregation: 'sum' | 'avg' | 'count' | 'count_distinct'
}

export interface MetricDefinitionV2Payload {
  version: 'v2'
  kind: 'ratio'
  scale: 1 | 100
  numerator: RatioPartPayload
  denominator: RatioPartPayload
}

export type MetricDefinition = MetricDefinitionPayload | MetricDefinitionV2Payload

export interface MetricResponse {
  metric_id: string
  dataset_id: string
  name: string
  description: string | null
  definition: MetricDefinition
  time_field_id: string | null
  status: 'active' | 'draft' | 'disabled'
  created_at: string
  updated_at: string
}

export interface FieldRole {
  role_id: string
  label: string
  expected_type: 'number' | 'text' | 'date'
  required: boolean
  suggest_keywords: string[]
  default_aggregation: 'sum' | 'avg' | 'count' | 'count_distinct'
}

export interface MetricTemplate {
  template_id: string
  name: string
  description: string
  kind: 'simple' | 'ratio'
  scale: 1 | 100
  roles: FieldRole[]
}

export interface TemplateApplyRequest {
  template_id: string
  field_mapping: Record<string, string>
  time_field_id?: string | null
  name?: string | null
}

export interface TemplateApplyResponse {
  template_id: string
  formula_text: string
  metric: MetricResponse
}

export interface MetricCreateRequest {
  name: string
  description?: string | null
  definition: MetricDefinitionPayload
  time_field_id?: string | null
}

export interface MetricUpdateRequest {
  name?: string
  description?: string | null
  definition?: MetricDefinitionPayload
  time_field_id?: string | null
}

// DP-071/072（FR-014）：指标变更历史
export interface MetricRevisionItem {
  revision: number
  change_type: 'created' | 'updated' | 'deleted'
  change_summary: string | null
  operator: string
  effective_at: string
  created_at: string
}

export interface MetricRevisionListResponse {
  metric_id: string
  total: number
  items: MetricRevisionItem[]
}

export interface MetricRevisionSnapshot {
  name: string
  description: string | null
  definition: unknown
  aggregation: string
  time_field_id: string | null
  status: string
}

export interface MetricRevisionDetail extends MetricRevisionItem {
  metric_id: string
  snapshot: MetricRevisionSnapshot
}

export async function listMetrics(datasetId: string): Promise<MetricResponse[]> {
  const res = await client.get(`/api/v1/datasets/${datasetId}/metrics`)
  return res.data as MetricResponse[]
}

export async function createMetric(datasetId: string, body: MetricCreateRequest): Promise<MetricResponse> {
  const res = await client.post(`/api/v1/datasets/${datasetId}/metrics`, body)
  return res.data as MetricResponse
}

export async function getMetric(metricId: string): Promise<MetricResponse> {
  const res = await client.get(`/api/v1/metrics/${metricId}`)
  return res.data as MetricResponse
}

export async function updateMetric(metricId: string, body: MetricUpdateRequest): Promise<MetricResponse> {
  const res = await client.put(`/api/v1/metrics/${metricId}`, body)
  return res.data as MetricResponse
}

export async function deleteMetric(metricId: string): Promise<void> {
  await client.delete(`/api/v1/metrics/${metricId}`)
}

export async function listMetricTemplates(): Promise<MetricTemplate[]> {
  const res = await client.get('/api/v1/metric-templates')
  return res.data as MetricTemplate[]
}

export async function applyMetricTemplate(
  datasetId: string,
  body: TemplateApplyRequest,
): Promise<TemplateApplyResponse> {
  const res = await client.post(`/api/v1/datasets/${datasetId}/metrics/from-template`, body)
  return res.data as TemplateApplyResponse
}

export async function listMetricRevisions(metricId: string): Promise<MetricRevisionListResponse> {
  const res = await client.get(`/api/v1/metrics/${metricId}/revisions`)
  return res.data as MetricRevisionListResponse
}

export async function getMetricRevision(
  metricId: string,
  revision: number,
): Promise<MetricRevisionDetail> {
  const res = await client.get(`/api/v1/metrics/${metricId}/revisions/${revision}`)
  return res.data as MetricRevisionDetail
}
