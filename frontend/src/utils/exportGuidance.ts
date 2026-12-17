export interface ExportChartLike {
  available?: boolean | null
  chart_type?: string | null
}

/** 导出复用该 run 当前保存的图表，不另建图表类型选择。 */
export function chartExportDescription(chart: ExportChartLike | null | undefined): string {
  if (!chart?.available) return '当前结果无可用图表，本次仅导出 CSV 与 Markdown'
  if (chart.chart_type === 'line') return '折线图（当前选择）'
  if (chart.chart_type === 'bar') return '柱状图（当前选择）'
  return '当前已保存图表（类型未登记）'
}
