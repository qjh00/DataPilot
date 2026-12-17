export type DateTimePresentationStatus = 'empty' | 'beijing' | 'original'

export interface DateTimePresentation {
  text: string
  status: DateTimePresentationStatus
}

const BEIJING_OFFSET_MS = 8 * 60 * 60 * 1000
const pad2 = (value: number): string => String(value).padStart(2, '0')

function validCalendarParts(
  year: number, month: number, day: number, hour: number, minute: number, second: number,
): boolean {
  if (month < 1 || month > 12 || day < 1 || day > 31) return false
  if (hour > 23 || minute > 59 || second > 59) return false
  const daysInMonth = new Date(Date.UTC(year, month, 0)).getUTCDate()
  return day <= daysInMonth
}

function parseApiTimestamp(value: string): number {
  const trimmed = value.trim()
  const dateOnly = /^(\d{4})-(\d{2})-(\d{2})$/.exec(trimmed)
  if (dateOnly) {
    const [, y, mo, d] = dateOnly
    if (!validCalendarParts(Number(y), Number(mo), Number(d), 0, 0, 0)) {
      return Number.NaN
    }
    return new Date(`${trimmed}T00:00:00Z`).getTime()
  }
  const match = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.\d{1,6})?)?(Z|[+-]\d{2}:\d{2})?$/.exec(trimmed)
  if (match) {
    const [, y, mo, d, h, mi, se = '00'] = match
    if (!validCalendarParts(Number(y), Number(mo), Number(d), Number(h), Number(mi), Number(se))) {
      return Number.NaN
    }
  }
  // 旧数据可能没有时区；DataPilot 的 UTC 写入约定要求按 UTC 解释，
  // 不能让浏览器把它当成本机时间后再次加 8 小时。
  const withoutZone = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?$/
  const normalized = withoutZone.test(trimmed) ? `${trimmed.replace(' ', 'T')}Z` : trimmed
  return new Date(normalized).getTime()
}

/**
 * 仅把系统时间展示为北京时间（UTC+8），不修改 API/DB 原始值。
 * 业务交易日期不应调用此函数，避免日期型字段被平移。
 */
export function getBeijingDateTimePresentation(
  value: string | null | undefined,
): DateTimePresentation {
  if (value == null || value === '') {
    return { text: '-', status: 'empty' }
  }

  const timestamp = parseApiTimestamp(value)
  if (!Number.isFinite(timestamp)) {
    return { text: `${value}（原始时间）`, status: 'original' }
  }

  // 使用固定偏移而不是访问者电脑时区，确保境外机器也按北京时间展示。
  const date = new Date(timestamp + BEIJING_OFFSET_MS)
  const year = String(date.getUTCFullYear()).padStart(4, '0')
  const text = `${year}-${pad2(date.getUTCMonth() + 1)}-${pad2(date.getUTCDate())} `
    + `${pad2(date.getUTCHours())}:${pad2(date.getUTCMinutes())}:${pad2(date.getUTCSeconds())}`
  return { text, status: 'beijing' }
}

/** @deprecated 使用 getBeijingDateTimePresentation；保留别名以减少无关改动。 */
export function getLocalDateTimePresentation(
  value: string | null | undefined,
): DateTimePresentation {
  return getBeijingDateTimePresentation(value)
}

export function formatBeijingDateTime(value: string | null | undefined): string {
  return getBeijingDateTimePresentation(value).text
}

/** @deprecated 使用 formatBeijingDateTime；系统时间不再跟随本机时区。 */
export function formatLocalDateTime(value: string | null | undefined): string {
  return formatBeijingDateTime(value)
}

/** 将用户输入的北京时间日期时间边界转换为后端可比较的 UTC ISO 瞬间。 */
export function beijingDateTimeToUtcIso(value: string | null | undefined): string | undefined {
  if (!value) return undefined
  const match = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2}))?$/.exec(value.trim())
  if (!match) return undefined
  const [, year, month, day, hour, minute, second = '00'] = match
  if (!validCalendarParts(
    Number(year), Number(month), Number(day), Number(hour), Number(minute), Number(second),
  )) return undefined
  const asUtc = Date.UTC(
    Number(year), Number(month) - 1, Number(day),
    Number(hour), Number(minute), Number(second),
  )
  return new Date(asUtc - BEIJING_OFFSET_MS).toISOString()
}

/** duration_ms 是分析总耗时，不是纯 SQL 执行耗时。 */
export function formatAnalysisDuration(ms: number | null | undefined): string {
  if (typeof ms !== 'number' || !Number.isFinite(ms) || ms < 0) return '-'
  if (ms < 1000) return `${ms} ms`
  return `${(ms / 1000).toFixed(2)}秒`
}
