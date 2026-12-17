export interface TrendColumn {
  name: string
  data_type: string
  semantic?: string | null
  time_grain?: 'week' | 'month' | 'quarter' | string | null
}

export interface TrendPresentation {
  columnName: string
  grain: string
  title: string
  noZeroFill: string
}

const GRAIN_LABELS: Record<string, string> = {
  week: '周（周一日期）',
  month: '月',
  quarter: '季度',
}

/** 只信任后端受控元数据，不根据中文列名或日期格式猜测。 */
export function getTrendPresentation(
  columns: TrendColumn[] | null | undefined,
): TrendPresentation | null {
  const period = (columns ?? []).find((column) => column.semantic === 'time_period')
  if (!period || !period.time_grain || !GRAIN_LABELS[period.time_grain]) return null
  const label = GRAIN_LABELS[period.time_grain]
  return {
    columnName: period.name,
    grain: period.time_grain,
    title: `${period.name} · 按${label}汇总`,
    noZeroFill: '仅展示有数据的周期；未返回的周期不代表 0，未做补零。',
  }
}
