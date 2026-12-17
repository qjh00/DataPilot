import client from './client'

// ---------------------------------------------------------------------------
// FR-067 MySQL 本地数据源（DP-102）：测试连接 / 库表 / 预览 / 导入 / 刷新
// 注意：连接参数仅存服务端 .env，前端不接触密码（BR-103）
// ---------------------------------------------------------------------------

export interface MysqlConnectionStatus {
  ok: boolean
  configured: boolean
  database: string
}

export interface MysqlTableInfo {
  table_name: string
  estimated_rows: number
  column_count: number
}

export interface MysqlTableList {
  database: string
  tables: MysqlTableInfo[]
}

export interface MysqlPreview {
  database: string
  table: string
  columns: string[]
  rows: Array<Array<string | null>>
  row_count: number
}

export interface MysqlImportResult {
  dataset_id: string
  name: string
  status: string
  row_count: number
  column_count: number
  data_version: number
}

export interface MysqlRefreshResult {
  dataset_id: string
  status: string
  data_version: number
  row_count: number
  column_count: number
  internal_table_name: string
  updated_at: string
}

export async function testConnection(): Promise<MysqlConnectionStatus> {
  const res = await client.post('/api/v1/mysql/test-connection')
  return res.data as MysqlConnectionStatus
}

export async function listMysqlTables(database = ''): Promise<MysqlTableList> {
  const res = await client.get('/api/v1/mysql/tables', { params: { database } })
  return res.data as MysqlTableList
}

export async function previewMysqlTable(
  database: string,
  table: string,
  limit = 20,
): Promise<MysqlPreview> {
  const res = await client.get('/api/v1/mysql/preview', {
    params: { database, table, limit },
  })
  return res.data as MysqlPreview
}

export async function importMysqlTable(
  database: string,
  table: string,
  name: string,
): Promise<MysqlImportResult> {
  const res = await client.post('/api/v1/mysql/import', { database, table, name })
  return res.data as MysqlImportResult
}

export async function refreshDatasetFromMysql(
  datasetId: string,
  database: string,
  table: string,
): Promise<MysqlRefreshResult> {
  const res = await client.post(`/api/v1/datasets/${datasetId}/mysql-refresh`, {
    database,
    table,
  })
  return res.data as MysqlRefreshResult
}
