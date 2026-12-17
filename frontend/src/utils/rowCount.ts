/** DP-130：统一行数、Top N、系统截断和历史记录文案。 */

export type TruncationReason = 'USER_LIMIT' | 'SYSTEM_LIMIT' | null

export interface RowCountLike {
  row_count?: number | null
  rowCount?: number | null
  total_row_count?: number | null
  totalRowCount?: number | null
  truncated?: boolean | null
  row_count_semantics_version?: number | null
  matched_row_count?: number | null
  answer_total_row_count?: number | null
  answer_total_known?: boolean | null
  truncation_reason?: TruncationReason
  user_limit?: number | null
}

export interface RowCountSummary {
  /** 主摘要，不包含有歧义的旧 total。 */
  primary: string
  /** 截断/历史提示；无提示为空字符串。 */
  detail: string
  isLegacy: boolean
}

function actualRows(source: RowCountLike): number | null {
  const raw: unknown = source.row_count ?? source.rowCount
  if (raw == null || raw === '') return null
  const value = Number(raw)
  return Number.isFinite(value) && value >= 0 ? value : null
}

export function getRowCountSummary(source: RowCountLike | null | undefined): RowCountSummary {
  const unknown: RowCountSummary = {
    primary: '暂无可用行数；结果尚未生成或当前状态没有结果',
    detail: '不能据此判断为 0 条或无符合条件数据。',
    isLegacy: source?.row_count_semantics_version != null && source.row_count_semantics_version !== 1,
  }
  if (!source) return unknown
  const rows = actualRows(source)
  if (rows === null) return unknown
  const version = source.row_count_semantics_version

  // EMPTY + 实际 0 行足以确认“无数据”，不依赖新版本字段；但旧记录不据此推断其他口径。
  if (rows === 0) {
    return {
      primary: '0 行，无符合条件数据',
      detail: version === 1 ? '' : '这是旧记录；其他完整行数与截断口径未登记。',
      isLegacy: version !== 1,
    }
  }

  if (version !== 1) {
    return {
      primary: `返回 ${rows} 行`,
      detail: '旧记录的完整行数口径未登记，不显示推测的总数或截断说明。',
      isLegacy: true,
    }
  }

  if (source.truncation_reason === 'USER_LIMIT') {
    const limit = source.user_limit ?? rows
    return {
      primary: `按要求显示前 ${limit} 项`,
      detail: `前 ${limit} 项之外仍有候选结果；这是用户指定的范围，不是系统返回上限截断。`,
      isLegacy: false,
    }
  }

  if (source.truncation_reason === 'SYSTEM_LIMIT' || source.truncated) {
    if (source.answer_total_known && source.answer_total_row_count != null) {
      return {
        primary: `显示前 ${rows} 行；符合条件共 ${source.answer_total_row_count} 行`,
        detail: '已达到系统返回上限，导出同样只保留当前系统允许的返回行数。',
        isLegacy: false,
      }
    }
    return {
      primary: `结果达到系统返回上限，仅显示前 ${rows} 行；答案总数未知`,
      detail: '已达到系统返回上限；未执行额外的分组总数统计，导出同样只保留当前系统允许的返回行数。',
      isLegacy: false,
    }
  }

  return {
    primary: `共 ${source.answer_total_row_count ?? rows} 行`,
    detail: '',
    isLegacy: false,
  }
}

export function getMatchedRowCountLabel(source: RowCountLike): string | null {
  if (source.row_count_semantics_version !== 1 || source.matched_row_count == null) {
    return null
  }
  return `匹配/参与计算的输入记录数：${source.matched_row_count}`
}
