export interface QueryConditionSource {
  time_range?: Record<string, unknown> | null
  filters?: Array<Record<string, unknown>> | null
  query_scope?: {
    available?: boolean
    time_range?: Record<string, unknown> | null
    filters?: Array<Record<string, unknown>> | null
  } | null
  dimensions?: Array<Record<string, unknown>> | null
  measurement?: Record<string, unknown> | null
}

export interface ConditionField {
  id: string
  label: string
}

const OP_LABELS: Record<string, string> = {
  eq: '等于',
  ne: '不等于',
  gt: '大于',
  gte: '大于等于',
  lt: '小于',
  lte: '小于等于',
  in: '属于',
  not_in: '不属于',
  contains: '包含',
  like: '包含',
  between: '介于',
}

function scalar(value: unknown): string {
  if (value == null || value === '') return '—'
  if (Array.isArray(value)) return value.map(scalar).join('、')
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

function fieldLabel(
  fieldId: unknown,
  fields: ConditionField[],
): string {
  const id = typeof fieldId === 'string' ? fieldId : ''
  return fields.find(field => field.id === id)?.label || '查询字段'
}

export function describeQueryConditions(
  evidence: QueryConditionSource | null | undefined,
  fields: ConditionField[] = [],
): { time: string; filters: string[]; available: boolean } {
  if (!evidence) return { time: '暂无证据', filters: [], available: false }
  const scope = evidence.query_scope
  if (scope && scope.available === false) {
    return { time: '历史运行未登记结构化条件，请查看执行 SQL', filters: [], available: false }
  }
  const time = scope ? scope.time_range : evidence.time_range
  const rawFilters = scope ? scope.filters : evidence.filters
  let timeText = '全部时间（未设置时间过滤）'
  if (time) {
    const rawTimeField = time.field
    const timeField = rawTimeField && typeof rawTimeField === 'object'
      ? (rawTimeField as Record<string, unknown>).field_label
      : null
    const prefix = typeof timeField === 'string' && timeField ? `${timeField}：` : ''
    const start = time.start ?? time.start_date ?? time.from
    const end = time.end ?? time.end_date ?? time.to
    if (start != null || end != null) {
      timeText = `${prefix}${scalar(start ?? '最早')} 至 ${scalar(end ?? '最新')}`
    } else if (time.kind === 'absolute') {
      timeText = `${prefix}${scalar(time.start ?? '最早')} 至 ${scalar(time.end ?? '最新')}（含首尾）`
    } else if (time.kind === 'relative') {
      timeText = `${prefix}相对时间：最近 ${scalar(time.value)} ${scalar(time.unit)}`
    } else {
      timeText = `${prefix}已设置时间条件：${scalar(time)}`
    }
    const grain = time.grain ?? time.trend_grain
    if (grain) timeText += `；统计周期：${scalar(grain)}`
  }
  const filters = (rawFilters ?? []).map((filter) => {
    const nestedField = filter.field
    const nestedLabel = nestedField && typeof nestedField === 'object'
      ? (nestedField as Record<string, unknown>).field_label
      : null
    const label = typeof filter.field_label === 'string'
      ? filter.field_label
      : (typeof nestedLabel === 'string' ? nestedLabel : fieldLabel(filter.field_id, fields))
    const op = typeof filter.op === 'string' ? filter.op : 'eq'
    const operator = OP_LABELS[op] ?? op
    const value = filter.value ?? filter.values
    return `${label} ${operator} ${scalar(value)}`
  })
  return { time: timeText, filters, available: true }
}

export interface ClarificationAnswerView {
  questionId: string
  question: string
  answer: string
  round: number
}

/** 只读取已保存的事件，不把答案重新拼成新问题。 */
export function extractClarificationAnswers(
  events: Array<{ event_type?: string; sequence?: number; payload?: Record<string, unknown> | null }> | null | undefined,
): ClarificationAnswerView[] {
  if (!Array.isArray(events)) return []
  const answers: ClarificationAnswerView[] = []
  for (const event of events) {
    if (event.event_type !== 'run.clarification_answered') continue
    const payload = event.payload ?? {}
    const round = typeof payload.round === 'number' ? payload.round : answers.length + 1
    const items = Array.isArray(payload.answers) ? payload.answers : []
    for (const raw of items) {
      if (!raw || typeof raw !== 'object') continue
      const item = raw as Record<string, unknown>
      answers.push({
        questionId: scalar(item.question_id),
        question: typeof item.question === 'string' ? item.question : '澄清问题',
        answer: typeof item.answer === 'string' && item.answer
          ? item.answer
          : (typeof item.option_label === 'string' ? item.option_label : '已选择选项'),
        round,
      })
    }
  }
  return answers
}
