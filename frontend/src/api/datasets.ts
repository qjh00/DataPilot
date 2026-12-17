import client from './client'

export interface DatasetSummary {
  dataset_id: string
  name: string
  kind: 'business' | 'summary' | 'dictionary'
  status: 'ready' | 'not_ready'
  row_count: number
  column_count: number
  source_file_id?: string
  created_at?: string
  updated_at?: string
  // DP-123：归属与共享（FR-072）；visibility 后端已归一化，NULL 不会出现
  owner_user_id?: string | null
  owner_username?: string | null
  visibility?: 'private' | 'team'
  quality?: {
    missing_count?: number
    duplicate_row_count?: number
    quality_hint?: string
  }
}

export interface DatasetDetail extends DatasetSummary {
  fields?: Array<{
    id: string
    ordinal: number
    source_name: string
    internal_name: string
    inferred_type: string
    effective_type: string
    type_source: string
    type_updated_at: string | null
    missing_count?: number
    non_null_count?: number
    sample_values?: string[]
  }>
  source?: {
    original_name: string
    mime_type: string
    size_bytes: number
    sha256: string
    created_at: string
  }
}

export interface DatasetPreview {
  columns: Array<{ name: string; index: number; type?: string }>
  rows: Array<Record<string, unknown>>
  total_rows_in_source: number
  truncated_to_preview_limit: boolean
  preview_limit: number
  duplicate_row_count?: number
}

export async function listDatasets(): Promise<DatasetSummary[]> {
  const res = await client.get('/api/v1/datasets')
  return (res.data as { datasets: DatasetSummary[] }).datasets
}

export async function getDataset(datasetId: string): Promise<DatasetDetail> {
  const res = await client.get(`/api/v1/datasets/${datasetId}`)
  return res.data as DatasetDetail
}

export async function getDatasetPreview(datasetId: string): Promise<DatasetPreview> {
  const res = await client.get(`/api/v1/datasets/${datasetId}/preview`)
  return res.data as DatasetPreview
}

export async function replaceDataset(
  datasetId: string, file: File,
): Promise<{ dataset_id: string; data_version: number; status: string }> {
  const form = new FormData()
  form.append('file', file, file.name)
  const res = await client.post(
    `/api/v1/datasets/${datasetId}/replace`,
    form,
    { headers: { 'Content-Type': 'multipart/form-data' } },
  )
  return res.data as { dataset_id: string; data_version: number; status: string }
}

// ---------------------------------------------------------------------------
// DP-049 删除数据集（FR-007）
// ---------------------------------------------------------------------------

export interface DatasetDeleteResult {
  dataset_id: string
  deleted: Record<string, number>
  warnings: string[]
}

export async function deleteDataset(datasetId: string): Promise<DatasetDeleteResult> {
  const res = await client.delete(`/api/v1/datasets/${datasetId}`)
  return res.data as DatasetDeleteResult
}

// ---------------------------------------------------------------------------
// DP-123 数据集共享设置切换（FR-072 私有↔团队共享）
// ---------------------------------------------------------------------------

export type DatasetVisibility = 'private' | 'team'

export interface VisibilityUpdateResult {
  dataset_id: string
  visibility: DatasetVisibility
  owner_user_id: string | null
  owner_username: string | null
  previous_visibility: DatasetVisibility
}

export async function renameDataset(
  datasetId: string,
  name: string,
): Promise<DatasetSummary> {
  const res = await client.patch<DatasetSummary>(
    `/api/v1/datasets/${encodeURIComponent(datasetId)}/name`,
    { name },
  )
  return res.data
}

export async function updateDatasetVisibility(
  datasetId: string,
  visibility: DatasetVisibility,
): Promise<VisibilityUpdateResult> {
  const res = await client.patch(
    `/api/v1/datasets/${datasetId}/visibility`,
    { visibility },
  )
  return res.data as VisibilityUpdateResult
}

// ---------------------------------------------------------------------------
// DP-030/031 字段类型手动修正（FR-004）
// ---------------------------------------------------------------------------

export type FieldTargetType = 'number' | 'date' | 'text'

export interface FieldCorrectionFailure {
  row_no: number
  value: string
  reason: string
}

export interface FieldCorrectionImpact {
  metric_id: string
  name: string
  valid: boolean
  reason: string | null
}

export interface FieldCorrectionResult {
  dataset_id: string
  field_id: string
  source_name: string
  inferred_type: string
  effective_type: string
  type_source: string
  changed: boolean
  data_version: number
  previous_data_version: number
  converted_rows: number
  total_non_null: number
  affected_metrics: FieldCorrectionImpact[]
}

export async function correctFieldType(
  datasetId: string,
  fieldId: string,
  targetType: FieldTargetType,
): Promise<FieldCorrectionResult> {
  const res = await client.patch(
    `/api/v1/datasets/${datasetId}/fields/${fieldId}/type`,
    { target_type: targetType },
  )
  return res.data as FieldCorrectionResult
}

// ---------------------------------------------------------------------------
// DP-053 关联声明（FR-062）
// ---------------------------------------------------------------------------

export type RelationJoinType = 'LEFT' | 'INNER'

export interface DatasetRelation {
  id: string
  left_dataset_id: string
  left_dataset_name?: string
  left_field_id: string
  left_field_label?: string
  right_dataset_id: string
  right_dataset_name?: string
  right_field_id: string
  right_field_label?: string
  join_type: RelationJoinType
  created_at: string
  updated_at: string
}

export interface RelationCreateBody {
  left_field_id: string
  right_dataset_id: string
  right_field_id: string
  join_type: RelationJoinType
}

export async function listRelations(datasetId: string): Promise<DatasetRelation[]> {
  const res = await client.get(`/api/v1/datasets/${datasetId}/relations`)
  return (res.data as { relations: DatasetRelation[] }).relations
}

export async function createRelation(
  datasetId: string,
  body: RelationCreateBody,
): Promise<DatasetRelation> {
  const res = await client.post(`/api/v1/datasets/${datasetId}/relations`, body)
  return res.data as DatasetRelation
}

export async function updateRelation(
  datasetId: string,
  relationId: string,
  joinType: RelationJoinType,
): Promise<DatasetRelation> {
  const res = await client.put(
    `/api/v1/datasets/${datasetId}/relations/${relationId}`,
    { join_type: joinType },
  )
  return res.data as DatasetRelation
}

export async function deleteRelation(
  datasetId: string,
  relationId: string,
): Promise<{ relation_id: string; deleted: boolean }> {
  const res = await client.delete(
    `/api/v1/datasets/${datasetId}/relations/${relationId}`,
  )
  return res.data as { relation_id: string; deleted: boolean }
}

// ---------------------------------------------------------------------------
// DP-061 推荐问题（FR-025）
// ---------------------------------------------------------------------------

export interface SuggestedQuestion {
  id: string
  text: string
}

export async function getSuggestedQuestions(
  datasetId: string,
): Promise<SuggestedQuestion[]> {
  const res = await client.get(
    `/api/v1/datasets/${datasetId}/suggested-questions`,
  )
  return (res.data as { items: SuggestedQuestion[] }).items
}
