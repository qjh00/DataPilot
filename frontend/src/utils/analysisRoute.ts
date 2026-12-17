export interface AnalysisRouteState {
  datasetId: string | null
  sessionId: string | null
  runId: string | null
}

export interface ParsedAnalysisRoute extends AnalysisRouteState {
  malformed: boolean
}

function readId(value: unknown): { value: string | null; malformed: boolean } {
  if (value == null || value === '') return { value: null, malformed: false }
  if (typeof value !== 'string') return { value: null, malformed: true }
  const trimmed = value.trim()
  if (!trimmed || trimmed.length > 128) return { value: null, malformed: true }
  return { value: trimmed, malformed: false }
}

/** 只解析记录 ID；问题、答案、结果和令牌永远不进入 URL。 */
export function parseAnalysisRoute(query: Record<string, unknown>): ParsedAnalysisRoute {
  const dataset = readId(query.datasetId)
  const session = readId(query.sessionId)
  const run = readId(query.runId)
  return {
    datasetId: dataset.value,
    sessionId: session.value,
    runId: run.value,
    malformed: dataset.malformed || session.malformed || run.malformed,
  }
}

export function buildAnalysisQuery(
  current: Partial<AnalysisRouteState>,
): Record<string, string> {
  const query: Record<string, string> = {}
  for (const key of ['datasetId', 'sessionId', 'runId'] as const) {
    const value = current[key]
    if (value) query[key] = value.trim()
  }
  return query
}

export function withoutRun(state: AnalysisRouteState): AnalysisRouteState {
  return { ...state, runId: null }
}
