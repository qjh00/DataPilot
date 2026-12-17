import client from './client'

export interface UploadSession {
  upload_id: string
  status: string // ready / confirmed / failed / awaiting_sheet_selection / parsing
  format?: string // csv | excel
  sheet_name?: string | null
  encoding?: string
  delimiter?: string
  row_count?: number
  column_count?: number
  preview?: unknown
  quality?: unknown
  dataset_id?: string
  error_code?: string
  error_detail?: string
  created_at?: string
  updated_at?: string
}

export interface WorksheetInfo {
  name: string
  row_count: number
  column_count: number
  hidden: boolean
}

export async function createUpload(file: File): Promise<UploadSession> {
  const form = new FormData()
  form.append('file', file, file.name)
  const res = await client.post('/api/v1/uploads', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  })
  return res.data as UploadSession
}

export async function getUpload(uploadId: string): Promise<UploadSession> {
  const res = await client.get(`/api/v1/uploads/${uploadId}`)
  return res.data as UploadSession
}

export async function listWorksheets(uploadId: string): Promise<WorksheetInfo[]> {
  const res = await client.get(`/api/v1/uploads/${uploadId}/worksheets`)
  return (res.data as { worksheets: WorksheetInfo[] }).worksheets
}

export async function selectSheet(uploadId: string, sheetName: string): Promise<UploadSession> {
  const res = await client.post(`/api/v1/uploads/${uploadId}/select-sheet`, { sheet_name: sheetName })
  return res.data as UploadSession
}

export async function confirmUpload(uploadId: string, name: string): Promise<{ dataset_id: string; upload_id: string }> {
  const res = await client.post(`/api/v1/uploads/${uploadId}/confirm`, { name })
  return res.data
}
