/**
 * DP-067 / FR-045 复制结果：TSV 文本格式化纯函数 + 剪贴板封装。
 * BR-055 复制内容与表格逐格一致（同源，不重新查询）；
 * BR-056 确定性拼接，不调用大模型；
 * EX-053 单元格内制表符/回车/换行统一替换为空格（TSV 策略），逗号/引号无特殊含义不转义。
 */
import type { ResultView } from '../api/runs'

export type CopyStatus = 'ok' | 'unsupported' | 'failed'

const TSV_BREAKING_CHARS = /[\t\r\n]/g

// 取值口径与 ResultTable.cellValue 一致：rows 为数组按列索引取值，兼容对象格式
function cellText(row: unknown, colIndex: number): string {
  let v: unknown = null
  if (Array.isArray(row)) {
    v = row[colIndex]
  } else if (row && typeof row === 'object') {
    const r = row as Record<string, unknown>
    v = Object.values(r)[colIndex] ?? r[String(colIndex)]
  }
  if (v === null || v === undefined) return ''
  return String(v).replace(TSV_BREAKING_CHARS, ' ')
}

function headerLine(result: ResultView): string {
  return (result.columns ?? [])
    .map((c) => String(c?.name ?? '').replace(TSV_BREAKING_CHARS, ' '))
    .join('\t')
}

function dataLine(result: ResultView, row: unknown): string {
  return (result.columns ?? []).map((_, i) => cellText(row, i)).join('\t')
}

/** 整表：表头 + 全部展示行（BR-055；截断结果只含展示行） */
export function resultToText(result: ResultView): string {
  const lines = [headerLine(result)]
  for (const row of result.rows ?? []) {
    lines.push(dataLine(result, row))
  }
  return lines.join('\n')
}

/** 单行：表头 + 该行（Q2=A 含表头） */
export function rowToText(result: ResultView, rowIndex: number): string {
  const row = result.rows?.[rowIndex]
  if (row === undefined || row === null) return ''
  return `${headerLine(result)}\n${dataLine(result, row)}`
}

/** 剪贴板写入封装：EX-051 不支持 / EX-052 写入失败 分别返回降级标记（BR-058） */
export async function copyText(text: string): Promise<CopyStatus> {
  if (typeof navigator === 'undefined' || !navigator.clipboard?.writeText) {
    return 'unsupported'
  }
  try {
    await navigator.clipboard.writeText(text)
    return 'ok'
  } catch {
    return 'failed'
  }
}
