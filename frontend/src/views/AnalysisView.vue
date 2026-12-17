<script setup lang="ts">
import { computed, onMounted, watch, ref, nextTick } from 'vue'

import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox, type InputInstance } from 'element-plus'
import { QuestionFilled } from '@element-plus/icons-vue'
import RunStatusCard from '../components/RunStatusCard.vue'
import ResultTable from '../components/ResultTable.vue'
import ResultChart from '../components/ResultChart.vue'
import EvidencePanel from '../components/EvidencePanel.vue'
import ErrorCard from '../components/ErrorCard.vue'
import GuideCard from '../components/GuideCard.vue'
import { useDatasetStore } from '../stores/dataset'
import { useSessionStore } from '../stores/session'
import { useRunStore } from '../stores/run'
import {
  listRelations,
  getSuggestedQuestions,
  type DatasetRelation,
  type SuggestedQuestion,
} from '../api/datasets'
import { triggerExport, type ExportResult } from '../api/exports'
import {
  submitFeedback,
  FEEDBACK_REASON_LABELS,
  getRun,
  getRunResult,
  getRunEvidence,
  type FeedbackReason,
  type ResultView,
  type EvidenceView,
  type RunStateResponse,
  type RunChartInfo,
} from '../api/runs'
import {
  listTurns,
  listSessions,
  type SessionSummary,
  type TurnItem,
} from '../api/sessions'
import {
  resultToText,
  copyText,
  type CopyStatus,
} from '../utils/copyText'
import { getRowCountSummary } from '../utils/rowCount'
import {
  buildAnalysisQuery,
  parseAnalysisRoute,
  type AnalysisRouteState,
} from '../utils/analysisRoute'
import { describeQueryConditions, extractClarificationAnswers } from '../utils/querySummary'
import { getLocalDateTimePresentation, formatAnalysisDuration, formatBeijingDateTime } from '../utils/dateTime'
import { chartExportDescription } from '../utils/exportGuidance'

const route = useRoute()
const router = useRouter()
const ds = useDatasetStore()
const sess = useSessionStore()
const run = useRunStore()

const questionInput = ref('')
const inheritContext = ref(false)
const questionInputRef = ref<InputInstance | null>(null)
const questionComposing = ref(false)
const evidenceVisible = ref(false)
const exporting = ref(false)
// 图表页签（FR-042，Q2=A：结果区「表格/图表」页签）
const resultTab = ref('table')
const currentChart = ref<RunChartInfo | null>(null)
watch(() => run.runId, () => { currentChart.value = null })
const chartTypeLabel = computed(() => chartExportDescription(currentChart.value))

// 澄清点选应答（DP-027/DP-089）：点选 → 结构化答案恢复同一运行，不拼接新问题
const selections = ref<Record<string, string>>({})
function toggleOption(questionId: string, optionId: string) {
  selections.value[questionId] =
    selections.value[questionId] === optionId ? '' : optionId
}
const hasSelection = computed(() =>
  Object.values(selections.value).some((v) => v)
)
// DP-089（BR-081）：结构化澄清应答——点选项提交到原 run 恢复执行（BR-080），
// 不再拼文本提新 run（DP-027 文本拼接路径下线，DEC-20261209-70）
function submitSelections() {
  const clar = run.clarification
  if (!clar || !clar.questions) return
  const answers = clar.questions
    .filter((q) => selections.value[q.question_id])
    .map((q) => ({
      question_id: q.question_id,
      option_id: selections.value[q.question_id],
    }))
  if (!answers.length) return
  void run.submitClarification(answers)
}
watch(
  () => run.clarification,
  () => {
    selections.value = {}
  }
)

async function handleExport() {
  if (!run.runId) {
    ElMessage.warning('运行 ID 不存在')
    return
  }
  try {
    await ElMessageBox.confirm(
      `CSV：当前结果数据；PNG：${chartTypeLabel.value}；Markdown：本次查询的结果口径与证据（含过滤条件、数据版本、SQL 和结果哈希）。`,
      '导出当前结果',
      { confirmButtonText: '开始导出', cancelButtonText: '取消', type: 'info' },
    )
  } catch {
    return
  }
  exporting.value = true
  try {
    const res: ExportResult = await triggerExport(run.runId)
    const links: string[] = []
    const base = '/api/v1/artifacts/'
    if (res.csv_artifact_id) {
      links.push(`<a href="${base}${res.csv_artifact_id}" download="result.csv">📄 CSV 数据</a>`)
    }
    if (res.markdown_artifact_id) {
      links.push(`<a href="${base}${res.markdown_artifact_id}" download="结果口径与证据.md">📋 结果口径与证据（Markdown）</a>`)
    }
    if (res.png_artifact_id) {
      links.push(`<a href="${base}${res.png_artifact_id}" download="chart.png">🖼️ 图表 PNG</a>`)
    }
    if (!links.length) {
      ElMessage.warning('导出生成失败，请重试')
      return
    }
    const exportSummary = getRowCountSummary(res)
    const truncNote = exportSummary.detail
      ? `（${exportSummary.primary}；${exportSummary.detail}）`
      : ''
    await ElMessageBox.alert(
      `导出完成${truncNote}。点击下方链接下载：<br><br>${links.join('<br>')}`,
      '导出成功',
      { dangerouslyUseHTMLString: true, confirmButtonText: '关闭' }
    )
  } catch (err: any) {
    const msg = err?.message || '导出失败'
    ElMessage.error(msg)
  } finally {
    exporting.value = false
  }
}

// 复制结果（DP-068 / FR-045）：整表 TSV 进剪贴板；失败走降级弹窗（Q3=A）
const copyFallbackVisible = ref(false)
const copyFallbackText = ref('')
const copyFallbackStatus = ref<CopyStatus>('failed')
const copyFallbackTextarea = ref<HTMLTextAreaElement | null>(null)

const copyFallbackReason = computed(() =>
  copyFallbackStatus.value === 'unsupported'
    ? '当前环境不支持自动复制（浏览器未提供剪贴板 API，常见于非 localhost 的 http 访问）。请在下方文本框全选后手动复制（Ctrl+C）。'
    : '自动复制被拒绝或失败。请在下方文本框全选后手动复制（Ctrl+C）。'
)

function showCopyFallback(payload: { text: string; status: CopyStatus }) {
  copyFallbackText.value = payload.text
  copyFallbackStatus.value = payload.status
  copyFallbackVisible.value = true
}

watch(copyFallbackVisible, async (visible) => {
  if (visible) {
    await nextTick()
    copyFallbackTextarea.value?.focus()
    copyFallbackTextarea.value?.select()
  }
})

async function handleCopy() {
  const result = run.result
  if (!result || result.empty) return
  const text = resultToText(result)
  const status = await copyText(text)
  if (status === 'ok') {
    const copySummary = getRowCountSummary(result)
    const truncNote = copySummary.detail ? `（${copySummary.primary}）` : ''
    ElMessage.success(`已复制 ${result.row_count} 行${truncNote}`)
    return
  }
  showCopyFallback({ text, status })
}

// 用户反馈（DP-045 / FR-053）：有用/无用 + 无用原因单选；未选原因由后端记「未分类」
const REASON_OPTIONS = [
  { value: 'metric_error', label: '口径错' },
  { value: 'data_error', label: '数据错' },
  { value: 'irrelevant', label: '答非所问' },
  { value: 'other', label: '其他' },
] as const

const feedbackSubmitting = ref(false)
const reasonPickerVisible = ref(false)
const editingFeedback = ref(false)
const selectedReason = ref<string>('')

const rateable = computed(() => run.state === 'SUCCEEDED' || run.state === 'EMPTY')

const feedbackLabel = computed(() => {
  const fb = run.feedback
  if (!fb) return ''
  if (fb.rating === 'useful') return '有用'
  return `无用 · ${FEEDBACK_REASON_LABELS[fb.reason ?? 'unclassified'] ?? '未分类'}`
})

async function doSubmitFeedback(rating: 'useful' | 'useless', reason?: string) {
  if (!run.runId) return
  const hadFeedback = !!run.feedback
  feedbackSubmitting.value = true
  try {
    await submitFeedback(
      run.runId,
      rating,
      rating === 'useless' ? (reason as FeedbackReason | undefined) : undefined
    )
    reasonPickerVisible.value = false
    editingFeedback.value = false
    selectedReason.value = ''
    ElMessage.success(hadFeedback ? '反馈已更新' : '反馈已提交')
    await run.pollOnce() // 与后端同步反馈状态
  } catch (err: any) {
    ElMessage.error(err?.message || '反馈提交失败')
  } finally {
    feedbackSubmitting.value = false
  }
}

watch(
  () => [run.runId, run.state],
  () => {
    reasonPickerVisible.value = false
    editingFeedback.value = false
    selectedReason.value = ''
  }
)

// ---------------------------------------------------------------------------
// FR-074：成功非空结果的 AI 解读（只读进入，点击后才生成）
// ---------------------------------------------------------------------------

const showExplanationCard = computed(
  () => run.state === 'SUCCEEDED' && !!run.result && !run.result.empty,
)

const runCountSummary = computed(() => getRowCountSummary({
  row_count: run.rowCount,
  total_row_count: run.totalRowCount,
  truncated: run.truncated,
  ...run.rowCountContract,
}))

const reviewCountSummary = computed(() => {
  const source = reviewResult.value ?? reviewEvidence.value
  if (source) return getRowCountSummary(source)
  return getRowCountSummary({
    row_count: reviewTurn.value?.run?.row_count,
    total_row_count: reviewTurn.value?.run?.total_row_count,
    truncated: reviewTurn.value?.run?.truncated,
    row_count_semantics_version: null,
  })
})

const explanationProgrammatic = computed(() => {
  const summary = run.explanation.programmaticSummary
  if (summary) return summary
  const count = run.result?.row_count ?? run.result?.rows.length ?? run.rowCount ?? 0
  return `查询完成：共 ${count} 行结果。请核对表格数据与证据口径。`
})

const conditionFields = computed(() => {
  const fromCatalog = (ds.currentDetail?.fields ?? []).map(field => ({
    id: field.id,
    label: field.source_name,
  }))
  const fromResult = (run.result?.columns ?? [])
    .filter(column => !!column.source_field_id)
    .map(column => ({
      id: column.source_field_id!,
      label: column.name,
    }))
  const seen = new Set<string>()
  return [...fromResult, ...fromCatalog].filter(field => {
    if (!field.id || seen.has(field.id)) return false
    seen.add(field.id)
    return true
  })
})
const runConditions = computed(() => describeQueryConditions(run.evidence, conditionFields.value))
const clarificationAnswers = computed(() => extractClarificationAnswers(run.events))
const reviewConditions = computed(() => describeQueryConditions(reviewEvidence.value, conditionFields.value))
const reviewAnswers = computed(() => extractClarificationAnswers(reviewRunEvents.value))
const reviewStartedAt = computed(() =>
  getLocalDateTimePresentation(reviewEvidence.value?.executed_at),
)

const explanationReady = computed(
  () => run.explanation.status === 'ready' && !!run.explanation.data?.summary,
)

const explanationObservations = computed(() => {
  const observations = run.explanation.data?.observations
  if (!Array.isArray(observations)) return []
  return observations.filter(
    (item): item is string => typeof item === 'string' && item.trim().length > 0,
  )
})

const EXPLANATION_REASON_LABELS: Record<string, string> = {
  no_model: 'AI 解读模型尚未配置或暂不可用',
  model_timeout: '模型响应超时，请稍后重试',
  model_unavailable: '模型连接或服务暂时不可用，请稍后重试',
  model_rate_limited: '模型请求过于频繁或触发限流，请稍后重试',
  model_config_error: '模型鉴权或配置不可用，请联系管理员检查',
  model_error: '模型未返回合规解读',
  validation_failed: '解读中的数字未通过结果溯源校验',
  result_not_available: '结果产物缺失或当前状态不可生成解读',
  empty_result: '空结果不能生成 AI 解读',
  explanation_not_available: '当前运行状态或结果产物已变化，暂不能生成解读',
  run_not_found: '当前运行不存在或已不可见',
}

const explanationReadFailed = computed(
  () => run.explanation.status === null && !!run.explanation.error && !run.explanation.loading,
)

const explanationShowWarning = computed(
  () =>
    !explanationReady.value &&
    !run.explanation.loading &&
    (run.explanation.status === 'unavailable' || !!run.explanation.error),
)

const explanationWarningTitle = computed(() =>
  run.explanation.status === 'unavailable'
    ? 'AI 解读暂不可用，已保留程序摘要，可重试'
    : 'AI 解读状态读取失败，已保留程序摘要，可重试',
)

const explanationUnavailableReason = computed(() => {
  const code = run.explanation.reason?.toLowerCase()
  if (code && EXPLANATION_REASON_LABELS[code]) return EXPLANATION_REASON_LABELS[code]
  const error = run.explanation.error
  if (error && /[\u4e00-\u9fff]/.test(error)) return error
  return '模型或解读服务暂时不可用，请稍后重试。'
})

const explanationActionText = computed(() => {
  if (run.explanation.loading) {
    return run.explanation.generating ? '正在生成…' : '读取中…'
  }
  if (explanationReadFailed.value) return '重试读取'
  return run.explanation.status === 'unavailable' ? '重试 AI 解读' : '生成 AI 解读'
})

async function handleExplanationAction() {
  const rid = run.runId
  if (!rid || run.explanation.loading) return
  if (explanationReadFailed.value) {
    await run.loadExplanation(rid)
  } else {
    await run.generateExplanation(rid)
  }
}

// 每次进入当前结果只自动 GET 一次；status/error/loading 会阻止重复请求，
// reset 清空解释状态与结果后，同一 runId 重新进入也可再次读取。绝不自动 POST。
watch(
  [
    () => run.runId,
    () => run.state,
    () => run.result,
    () => run.explanation.status,
    () => run.explanation.loading,
    () => run.explanation.error,
  ],
  () => {
    const rid = run.runId
    if (
      rid &&
      run.state === 'SUCCEEDED' &&
      run.result &&
      !run.result.empty &&
      run.explanation.status === null &&
      !run.explanation.loading &&
      !run.explanation.error
    ) {
      void run.loadExplanation(rid)
    }
  },
  { immediate: true },
)

let restoringFromRoute = false

function syncAnalysisRoute(next: Partial<AnalysisRouteState>, replace = true) {
  const query = buildAnalysisQuery({
    datasetId: ds.currentDatasetId,
    sessionId: sess.sessionId,
    runId: run.runId,
    ...next,
  })
  const current = buildAnalysisQuery({
    datasetId: typeof route.query.datasetId === 'string' ? route.query.datasetId : null,
    sessionId: typeof route.query.sessionId === 'string' ? route.query.sessionId : null,
    runId: typeof route.query.runId === 'string' ? route.query.runId : null,
  })
  if (JSON.stringify(query) === JSON.stringify(current)) return
  void router[replace ? 'replace' : 'push']({ path: route.path, query })
    .catch(() => {
      // 相同导航或并发替换由 vue-router 去重，不影响已恢复的运行状态。
    })
}

async function restoreFromRoute(): Promise<boolean> {
  const parsed = parseAnalysisRoute(route.query as Record<string, unknown>)
  if (parsed.malformed) {
    ElMessage.error('地址中的会话或运行编号无效，请从历史会话重新打开')
    syncAnalysisRoute({ sessionId: null, runId: null })
    return false
  }
  if (!parsed.sessionId && !parsed.runId) return false
  if (parsed.runId && !parsed.sessionId) {
    ElMessage.error('恢复运行时缺少会话编号，请从历史会话重新打开')
    syncAnalysisRoute({ sessionId: null, runId: null })
    return false
  }
  if (!parsed.datasetId) {
    ElMessage.error('恢复查询时缺少数据集编号')
    syncAnalysisRoute({ sessionId: null, runId: null })
    return false
  }
  restoringFromRoute = true
  try {
    if (ds.currentDatasetId !== parsed.datasetId) {
      const selected = await ds.selectDataset(parsed.datasetId)
      if (!selected) {
        ElMessage.error(ds.error || '数据集不存在或无权访问')
        syncAnalysisRoute({ sessionId: null, runId: null })
        return false
      }
    }
    const resumed = await sess.resumeSession(parsed.sessionId!)
    if (!resumed || sess.datasetId !== parsed.datasetId) {
      ElMessage.error(sess.error || '会话不存在、无权访问或不属于该数据集')
      syncAnalysisRoute({ sessionId: null, runId: null })
      return false
    }
    if (parsed.runId) {
      // 不依赖最近 50 轮列表判断归属：运行详情返回的 session_id 是权威来源，
      // 也避免长会话中的旧 run 被误判为“不属于当前会话”。
      const restored = await run.restoreRun(parsed.runId, null)
      if (!restored) {
        const status = run.apiErrorStatus
        const retryable = status === 0 || (status != null && status >= 500)
        ElMessage.error(
          retryable
            ? (run.apiError || '暂时无法恢复运行，请稍后重试；地址已保留')
            : (run.apiError || '运行不存在、无权查看或不属于当前会话'),
        )
        if (!retryable) syncAnalysisRoute({ runId: null })
        return false
      }
      askedInSession.value = true
    }
    history.value = await listTurns(parsed.sessionId!, 200)
      .then(resp => resp.items)
      .catch(() => [])
    return true
  } finally {
    restoringFromRoute = false
  }
}

onMounted(async () => {
  // FIX-04：无论从哪个入口进来都先拉取数据集列表，保证选择框始终可见
  await ds.loadDatasets()
  const parsed = parseAnalysisRoute(route.query as Record<string, unknown>)
  if (parsed.datasetId && (parsed.sessionId || parsed.runId)) restoringFromRoute = true
  try {
    if (parsed.datasetId) {
      const selected = ds.currentDatasetId === parsed.datasetId
        || await ds.selectDataset(parsed.datasetId)
      if (selected) {
        const restored = await restoreFromRoute()
        // 只有“没有 session/run 的普通数据集入口”或无效参数清理后才新建会话；
        // 已有恢复目标失败时不得静默创建新会话掩盖错误。
        if (!restored && !parsed.sessionId && !parsed.runId) {
          await sess.ensureSession(ds.currentDatasetId ?? undefined)
        }
      }
    }
  } finally {
    restoringFromRoute = false
  }
})

watch(() => ds.currentDatasetId, async (newId, oldId) => {
  if (newId && newId !== oldId) {
    // 切换数据集：重置 run，确保新会话；URL 恢复期间不得另建会话。
    run.reset()
    if (!sess.switching && !restoringFromRoute) await sess.ensureSession(newId)
    if (!restoringFromRoute) {
      syncAnalysisRoute({ datasetId: newId, sessionId: null, runId: null })
    }
  }
})

watch(() => sess.sessionId, (sid) => {
  if (sid && !restoringFromRoute) syncAnalysisRoute({ sessionId: sid, runId: null })
})
watch(() => run.runId, (rid) => {
  if (rid) syncAnalysisRoute({ runId: rid })
})
watch(() => route.query.runId, (value, oldValue) => {
  const rid = typeof value === 'string' ? value : null
  const previous = typeof oldValue === 'string' ? oldValue : null
  if (rid && rid !== run.runId && !restoringFromRoute) {
    void restoreFromRoute()
    return
  }
  // 仅响应浏览器后退导致的“从有到无”；自身 replace 清理不反向重建会话。
  if (!rid && previous && run.runId === previous && !restoringFromRoute) {
    run.reset()
    syncAnalysisRoute({ runId: null })
  }
})

// ---------------------------------------------------------------------------
// DP-056 / UI-C13：会话数据范围选择器（关联数据集勾选）
// ---------------------------------------------------------------------------

interface JoinOption {
  datasetId: string
  relationId: string
  datasetName: string
  relationDesc: string
}

const relations = ref<DatasetRelation[]>([])
const checkedJoined = ref<string[]>([])
const scopePanelRef = ref<HTMLElement | null>(null)
const scopeFlash = ref(false)

const currentDatasetKind = computed(
  () => ds.datasets.find((d) => d.dataset_id === ds.currentDatasetId)?.kind ?? null,
)
const showScopePanel = computed(
  () => !!ds.currentDatasetId && currentDatasetKind.value === 'business',
)

// 可关联数据集 = 与当前主数据集存在关联声明的另一侧数据集（去重）
const joinOptions = computed<JoinOption[]>(() => {
  const me = ds.currentDatasetId
  if (!me) return []
  const nameOf = (id: string, fallback?: string) =>
    fallback ?? ds.datasets.find((d) => d.dataset_id === id)?.name ?? ''
  const options: JoinOption[] = []
  const seen = new Set<string>()
  for (const rel of relations.value) {
    const iAmLeft: boolean = rel.left_dataset_id === me
    const otherId: string = iAmLeft ? rel.right_dataset_id : rel.left_dataset_id
    if (!otherId || otherId === me || seen.has(otherId)) continue
    seen.add(otherId)
    const myName = nameOf(me, iAmLeft ? rel.left_dataset_name : rel.right_dataset_name)
    const otherName = nameOf(otherId, iAmLeft ? rel.right_dataset_name : rel.left_dataset_name)
    // 业务语言关联描述：数据集名.业务字段名 ↔ 数据集名.业务字段名（不展示 internal 内部字段）
    const myField = (iAmLeft ? rel.left_field_label : rel.right_field_label) ?? '关联字段'
    const otherField = (iAmLeft ? rel.right_field_label : rel.left_field_label) ?? '关联字段'
    options.push({
      datasetId: otherId,
      relationId: rel.id,
      datasetName: otherName || '未知数据集',
      relationDesc: `${myName}.${myField} ↔ ${otherName || '未知数据集'}.${otherField}`,
    })
  }
  return options
})

// 会话头展示的数据范围：joined 为空时只显示主数据集名
const scopeText = computed(() => {
  const nameOf = (id: string) =>
    ds.datasets.find((d) => d.dataset_id === id)?.name ?? '未知数据集'
  const ids = sess.scope?.dataset_ids?.length
    ? sess.scope.dataset_ids
    : ds.currentDatasetId
      ? [ds.currentDatasetId]
      : []
  if (!ids.length) return ''
  const joinedCount = Math.max(ids.length - 1, 0)
  return `数据范围：${ids.map(nameOf).join(' + ')}${joinedCount ? `（${joinedCount} 条关联）` : ''}`
})

// 运行执行中（与输入区同口径）或范围保存中时，勾选区整体禁用
const scopeDisabled = computed(() => !run.canSubmit || sess.scopeSaving)

async function loadRelations() {
  const id = ds.currentDatasetId
  if (!id) {
    relations.value = []
    return
  }
  try {
    relations.value = await listRelations(id)
  } catch {
    relations.value = []
  }
  syncCheckedFromScope()
}

// 以服务端登记的范围为准同步勾选状态（成功后确认 / 失败后回退都走这里）
function syncCheckedFromScope() {
  const scope = sess.scope
  if (!scope || scope.session_id !== sess.sessionId) return
  // 切换数据集后新旧会话交替的间隙：旧会话的范围不作数
  if (scope.primary_dataset_id && scope.primary_dataset_id !== ds.currentDatasetId) return
  checkedJoined.value = scope.joined
    .map((j) => j.dataset_id)
    .filter((id) => joinOptions.value.some((o) => o.datasetId === id))
}

// 勾选变更即调用 PUT scope（整单替换，主数据集 = 当前会话数据集）
async function onJoinedChange(value: Array<string | number | boolean>) {
  const before = checkedJoined.value
  const next = value.map((v) => String(v))
  if (next.length > 2) return // 勾选上限 2 个
  checkedJoined.value = next
  try {
    await sess.replaceScope(
      joinOptions.value
        .filter((o) => next.includes(o.datasetId))
        .map((o) => ({ dataset_id: o.datasetId, relation_id: o.relationId })),
    )
    ElMessage.success('数据范围已更新')
    syncCheckedFromScope()
  } catch (err) {
    checkedJoined.value = before
    ElMessage.error((err as Error)?.message || '数据范围更新失败')
  }
}

// UI-C13：切换数据集后重新拉取可关联数据集
watch(
  () => ds.currentDatasetId,
  (newId) => {
    checkedJoined.value = []
    if (!newId) {
      relations.value = []
      return
    }
    void loadRelations()
  },
  { immediate: true },
)

// UI-C13：会话就绪后拉取已登记的数据范围
watch(
  () => sess.sessionId,
  async () => {
    await sess.loadScope()
    syncCheckedFromScope()
  },
  { immediate: true },
)

// ---------------------------------------------------------------------------
// DP-056 / UI-C14：跨域引导卡 / 边界拒答卡动作
// ---------------------------------------------------------------------------

const guideErrorCode = computed(() => {
  const code = run.error?.code
  return code === 'JOIN_NOT_DECLARED' || code === 'JOIN_NOT_SUPPORTED' ? code : null
})

// FR-064 补全（DEC-20261209-58）：澄清卡"去声明关联"直达入口。
// 判定绑定提示词契约措辞：parse_intent v10【关联引用】规定缺关联时澄清须
// 说明"缺少数据关联声明"（实测措辞含"关联声明"字样），据此文本判定。
const clarificationNeedsRelation = computed(() =>
  (run.clarification?.questions ?? []).some(q => /关联声明|声明关联/.test(q.text)),
)

// 去声明关联 → 数据集详情页
function goDeclareRelation() {
  if (ds.currentDatasetId) router.push(`/datasets/${ds.currentDatasetId}`)
}

// 修改问题 → 聚焦问题输入框
function focusQuestionInput() {
  questionInputRef.value?.focus()
}

// 查看当前范围 → 滚动到范围选择区并高亮
function scrollToScope() {
  const el = scopePanelRef.value
  if (!el) return
  el.scrollIntoView({ behavior: 'smooth', block: 'center' })
  scopeFlash.value = true
  window.setTimeout(() => {
    scopeFlash.value = false
  }, 1600)
}

const noDataset = computed(() => !ds.currentDatasetId && ds.datasets.length === 0)

function onQuestionKeydown(event: KeyboardEvent) {
  // 中文/日文等输入法组词期间的 Enter 只用于选词，不能提交问题。
  if (event.isComposing || questionComposing.value || event.keyCode === 229) return
  if (event.key === 'Enter' && !event.shiftKey && !event.defaultPrevented) {
    event.preventDefault()
    void onSubmit()
  }
}

async function onSubmit() {
  if (!ds.currentDatasetId) {
    ElMessage.warning('请先选择数据集')
    return
  }
  if (!questionInput.value.trim()) {
    ElMessage.warning('问题不能为空')
    return
  }
  // 先确保会话存在
  const sid = await sess.ensureSession(ds.currentDatasetId)
  if (!sid) {
    ElMessage.error('无法创建会话，请检查后端连接')
    return
  }
  askedInSession.value = true // FR-025 / Q2=A：提问后不再显示推荐
  const ok = await run.submitQuestion(questionInput.value, inheritContext.value)
  if (ok) {
    // 提交后清空输入，并恢复“默认不继承”，避免下一轮误带旧条件。
    questionInput.value = ''
    inheritContext.value = false
    syncAnalysisRoute({ sessionId: sid, runId: run.runId })
  }
}

// ---------------------------------------------------------------------------
// DP-061 / FR-025 推荐问题：仅首轮空闲态显示（Q2=A），点击即自动提交（Q1=A）
// ---------------------------------------------------------------------------

const suggestions = ref<SuggestedQuestion[]>([])
const askedInSession = ref(false) // 本轮会话是否已提交过问题

const showSuggestions = computed(
  () =>
    !askedInSession.value &&
    run.canSubmit &&
    !!ds.currentDatasetId &&
    suggestions.value.length > 0,
)

async function loadSuggestions() {
  const id = ds.currentDatasetId
  suggestions.value = []
  if (!id) return
  try {
    suggestions.value = await getSuggestedQuestions(id)
  } catch {
    suggestions.value = [] // EX-046：失败静默隐藏，不阻塞提问主流程
  }
}

watch(
  () => ds.currentDatasetId,
  () => {
    askedInSession.value = false // 切换数据集恢复首轮（Q2=A）
    void loadSuggestions()
  },
  { immediate: true },
)

async function onSuggestionClick(text: string) {
  if (!ds.currentDatasetId) return
  const sid = await sess.ensureSession(ds.currentDatasetId)
  if (!sid) {
    ElMessage.error('无法创建会话，请检查后端连接')
    return
  }
  askedInSession.value = true
  // BR-049：点击即原文提交，走正常解析/澄清/校验链路，不跳过任何环节
  const ok = await run.submitQuestion(text)
  if (ok) syncAnalysisRoute({ sessionId: sid, runId: run.runId })
}

const datasetSummary = computed(() => ds.currentDetail)

// ---------------------------------------------------------------------------
// DP-088：会话历史面板（FR-066 子能力 B）：历史轮次可回看
// ---------------------------------------------------------------------------

const history = ref<TurnItem[]>([])
const historyOpen = ref(false)

const STATE_LABELS: Record<string, string> = {
  CREATED: '已创建',
  PARSING: '解析中',
  PENDING_CLARIFICATION: '待澄清',
  GENERATING: '生成查询中',
  VALIDATING: '校验中',
  EXECUTING: '执行中',
  VERIFYING: '核验中',
  SUCCEEDED: '成功',
  EMPTY: '无数据',
  REFUSED: '已拒答',
  TIMED_OUT: '超时',
  FAILED: '失败',
}

function stateLabel(state?: string | null): string {
  return (state && STATE_LABELS[state]) || '未知'
}

function stateTagType(state?: string | null): 'success' | 'danger' | 'warning' | 'info' {
  if (state === 'SUCCEEDED' || state === 'EMPTY') return 'success'
  if (state === 'FAILED' || state === 'REFUSED' || state === 'TIMED_OUT') return 'danger'
  if (state === 'PENDING_CLARIFICATION') return 'warning'
  return 'info'
}

async function loadHistory() {
  const sid = sess.sessionId
  if (!sid) return
  try {
    const resp = await listTurns(sid)
    if (sess.sessionId === sid) history.value = resp.items
  } catch {
    // 历史加载失败不阻塞提问主流程；旧会话的迟到错误也不清空新会话
  }
}

// 历史回看（结果表格 + 来源与口径摘要）
const reviewVisible = ref(false)
const reviewLoading = ref(false)
const reviewTurn = ref<TurnItem | null>(null)
const reviewResult = ref<ResultView | null>(null)
const reviewEvidence = ref<EvidenceView | null>(null)
const reviewRunEvents = ref<RunStateResponse['events']>([])

async function openReview(turn: TurnItem) {
  reviewTurn.value = turn
  reviewResult.value = null
  reviewEvidence.value = null
  reviewRunEvents.value = []
  reviewVisible.value = true
  const runId = turn.run?.run_id
  if (!runId) return
  reviewLoading.value = true
  try {
    try {
      const state = await getRun(runId)
      if (reviewTurn.value?.run?.run_id === runId) reviewRunEvents.value = state.events ?? []
    } catch {
      reviewRunEvents.value = []
    }
    if (turn.run?.result_available) {
      try {
        reviewResult.value = await getRunResult(runId)
      } catch {
        reviewResult.value = null // EX-066：产物缺失/不可用 → 显示占位
      }
    }
    if (turn.run?.evidence_available) {
      try {
        reviewEvidence.value = await getRunEvidence(runId)
      } catch {
        reviewEvidence.value = null
      }
    }
  } finally {
    reviewLoading.value = false
  }
}

watch(
  () => run.state,
  (state) => {
    if (state && run.isTerminal) void loadHistory()
  },
)
// REM-05：跨会话历史列表与恢复。只读取既有轮次，不重新提交问题。
const sessionHistory = ref<SessionSummary[]>([])
const sessionHistoryTotal = ref(0)
const sessionHistoryOpen = ref(false)
const sessionHistoryLoading = ref(false)
const sessionHistoryError = ref<string | null>(null)

async function loadSessionHistory() {
  sessionHistoryLoading.value = true
  sessionHistoryError.value = null
  try {
    const resp = await listSessions({
      dataset_id: ds.currentDatasetId ?? undefined,
      limit: 50,
      offset: 0,
    })
    sessionHistory.value = resp.items
    sessionHistoryTotal.value = resp.total
  } catch (e) {
    sessionHistoryError.value = (e as Error).message || '历史会话加载失败'
  } finally {
    sessionHistoryLoading.value = false
  }
}

async function toggleSessionHistory() {
  sessionHistoryOpen.value = !sessionHistoryOpen.value
  if (sessionHistoryOpen.value) await loadSessionHistory()
}

watch(
  () => ds.currentDatasetId,
  () => {
    if (sessionHistoryOpen.value) void loadSessionHistory()
  },
)

function closeReview() {
  reviewVisible.value = false
  reviewTurn.value = null
  reviewResult.value = null
  reviewEvidence.value = null
  reviewRunEvents.value = []
}

async function resumeHistoricalSession(item: SessionSummary) {
  if (sess.restoring || item.session_id === sess.sessionId) return
  run.reset()
  closeReview()
  questionInput.value = ''
  selections.value = {}
  history.value = []
  const ok = await sess.resumeSession(item.session_id)
  if (!ok) {
    ElMessage.error(sess.error || '会话不存在或无权访问')
    return
  }
  historyOpen.value = true
  askedInSession.value = history.value.length > 0
  syncAnalysisRoute({ sessionId: item.session_id, runId: null })
  await loadHistory()
  askedInSession.value = history.value.length > 0
  if (sess.sessionId !== item.session_id) return
  await loadRelations()
  await loadSessionHistory()
  ElMessage.success('已恢复历史会话，可展开历史轮次查看结果')
}

watch(
  () => sess.sessionId,
  (sid) => {
    history.value = []
    closeReview()
    if (sid) void loadHistory()
  },
)
</script>

<template>
  <div class="analysis-page">
    <!-- 数据集选择栏 -->
    <div class="dataset-bar">
      <el-select
        v-if="ds.datasets.length > 0"
        v-model="ds.currentDatasetId"
        placeholder="选择数据集"
        filterable
        class="dataset-select"
        :loading="ds.loading"
      >
        <el-option-group label="可分析">
          <el-option
            v-for="d in ds.datasets.filter(x => x.kind !== 'dictionary')"
            :key="d.dataset_id"
            :label="`${d.name} · ${d.row_count}行 × ${d.column_count}列`"
            :value="d.dataset_id"
            :disabled="d.status !== 'ready'"
          />
        </el-option-group>
      </el-select>
      <el-button
        link
        type="primary"
        :loading="sessionHistoryLoading"
        @click="toggleSessionHistory"
      >
        {{ sessionHistoryOpen ? '收起历史会话' : '历史会话' }}
      </el-button>
      <el-button link type="primary" @click="router.push('/datasets')">
        管理数据集 →
      </el-button>
      <span v-if="datasetSummary?.kind === 'summary'" class="hint">
        汇总表可独立单表只读分析，不支持与其他表关联。
      </span>
      <span v-else class="hint">
        只读分析 · 仅可使用已声明的数据关联 · 结果最多展示 500 行
      </span>
      <!-- UI-C13：会话头展示当前数据范围 -->
      <span v-if="scopeText" class="scope-text">{{ scopeText }}</span>
    </div>

    <section v-if="sessionHistoryOpen" class="session-history-panel" aria-label="跨会话历史">
      <div class="session-history-head">
        <strong>我的历史会话</strong>
        <span>共 {{ sessionHistoryTotal }} 个，仅显示当前数据集；点击后恢复，不会重新提问。</span>
      </div>
      <el-alert
        v-if="sessionHistoryError"
        :title="sessionHistoryError"
        type="error"
        :closable="false"
        show-icon
      />
      <el-empty
        v-else-if="!sessionHistoryLoading && !sessionHistory.length"
        description="当前数据集还没有历史会话"
        :image-size="64"
      />
      <div v-else class="session-history-list">
        <button
          v-for="item in sessionHistory"
          :key="item.session_id"
          type="button"
          class="session-history-item"
          :disabled="sess.restoring"
          @click="resumeHistoricalSession(item)"
        >
          <span class="session-history-question">
            {{ item.first_question || '（暂无问题）' }}
          </span>
          <span class="session-history-meta">
            {{ item.turn_count ?? 0 }} 轮 · {{ formatBeijingDateTime(item.updated_at || item.created_at) }}
            {{ item.session_id === sess.sessionId ? '· 当前会话' : '' }}
          </span>
        </button>
      </div>
    </section>

    <!-- UI-C13：关联数据集勾选区（DP-056 / FR-063） -->
    <div
      v-if="showScopePanel"
      ref="scopePanelRef"
      class="scope-panel"
      :class="{ 'scope-flash': scopeFlash }"
    >
      <div class="scope-title">关联数据集</div>
      <div v-if="joinOptions.length" class="scope-options">
        <el-checkbox-group
          :model-value="checkedJoined"
          :disabled="scopeDisabled"
          @change="onJoinedChange"
        >
          <el-checkbox
            v-for="opt in joinOptions"
            :key="opt.datasetId"
            :value="opt.datasetId"
            :disabled="checkedJoined.length >= 2 && !checkedJoined.includes(opt.datasetId)"
            class="scope-option"
          >
            <span class="scope-option-name">{{ opt.datasetName }}</span>
            <span class="scope-option-desc">{{ opt.relationDesc }}</span>
          </el-checkbox>
        </el-checkbox-group>
        <div v-if="checkedJoined.length >= 2" class="scope-limit-hint">
          最多同时关联 3 份数据集（1 主 + 2 关联）
        </div>
      </div>
      <div v-else class="scope-empty">
        <span>暂无可关联的数据集。</span>
        <el-button link type="primary" @click="goDeclareRelation">去声明关联</el-button>
      </div>
    </div>

    <!-- 空状态：还没选数据集 -->
    <el-empty
      v-if="noDataset"
      description="还没有数据集，可先上传 CSV/Excel、从 MySQL 导入，或在数据集页面选择。"
    >
      <el-button type="primary" @click="router.push('/datasets')">去数据集工作台</el-button>
    </el-empty>

    <div v-else class="main-grid">
      <!-- 左侧：对话区 -->
      <div class="conversation-col">
        <!-- 历史记录（FR-066 / DP-088）：历史轮次可回看 -->
        <div v-if="history.length" class="history-panel">
          <button
            type="button"
            class="history-header"
            aria-controls="history-list"
            :aria-expanded="historyOpen"
            @click="historyOpen = !historyOpen"
          >
            <span class="history-title">历史记录（{{ history.length }} 轮）</span>
            <span class="history-toggle">{{ historyOpen ? '收起' : '展开' }}</span>
          </button>
          <div v-if="historyOpen" id="history-list" class="history-list">
            <button
              v-for="t in history"
              :key="t.turn_id"
              type="button"
              class="history-item"
              :aria-label="`回看第 ${t.sequence} 轮：${t.question}`"
              @click="openReview(t)"
            >
              <span class="history-seq">#{{ t.sequence }}</span>
              <span class="history-question">{{ t.question }}</span>
              <el-tag size="small" :type="stateTagType(t.run?.state)">
                {{ stateLabel(t.run?.state) }}
              </el-tag>
            </button>
          </div>
        </div>

        <!-- 当前问题 + 状态 -->
        <div v-if="run.question" class="question">
          <div class="question-label">你:</div>
          <div class="question-text">{{ run.question }}</div>
        </div>

        <section
          v-if="run.evidence || clarificationAnswers.length"
          class="confirmed-context-card"
          aria-label="问题与已确认口径"
        >
          <h4>问题与已确认口径</h4>
          <p v-if="run.question" class="confirmed-original">原问题：{{ run.question }}</p>
          <template v-if="clarificationAnswers.length">
            <div
              v-for="(item, index) in clarificationAnswers"
              :key="`${item.round}-${item.questionId}-${index}`"
              class="confirmed-answer"
            >
              第 {{ item.round }} 轮 · {{ item.question }} <strong>{{ item.answer }}</strong>
            </div>
          </template>
          <p v-else-if="run.state && run.state !== 'PENDING_CLARIFICATION'" class="muted-small">
            本运行未登记澄清答案；旧记录如缺失明细，不会根据问题文本推测。
          </p>
          <template v-if="run.evidence">
            <p>实际时间范围：{{ runConditions.time }}</p>
            <p v-if="!runConditions.available">结构化过滤条件未登记，请查看证据中的执行 SQL。</p>
            <p v-else-if="runConditions.filters.length">
              实际过滤条件：{{ runConditions.filters.join('；') }}
            </p>
            <p v-else>实际过滤条件：无额外渠道等过滤</p>
          </template>
        </section>

        <RunStatusCard
          v-if="run.state"
          :state="run.state"
          :elapsed-ms="run.elapsedMs"
          :events="run.events"
        />

        <!-- UI-C14：跨域引导卡 / 边界拒答卡（JOIN_NOT_DECLARED / JOIN_NOT_SUPPORTED） -->
        <GuideCard
          v-if="guideErrorCode"
          :error="run.error"
          @go-declare="goDeclareRelation"
          @edit-question="focusQuestionInput"
          @show-scope="scrollToScope"
        />

        <ErrorCard
          v-else-if="run.state === 'FAILED' || run.state === 'REFUSED' || run.state === 'TIMED_OUT'"
          :state="run.state"
          :error="run.error"
          :api-error="run.apiError"
        />

        <!-- 澄清问题（模型认为信息不足） -->
        <div v-if="run.state === 'PENDING_CLARIFICATION' && run.clarification" class="clarification-card">
          <el-alert
            title="需要补充信息"
            type="warning"
            show-icon
            :closable="false"
          >
            <template #default>
              <div class="clarification-list">
                <div
                  v-for="q in run.clarification.questions"
                  :key="q.question_id"
                  class="clarification-item"
                >
                  <el-icon><QuestionFilled /></el-icon>
                  <div class="clarification-question">
                    <span>{{ q.text }}</span>
                    <div v-if="q.options && q.options.length" class="clarification-options">
                      <button
                        v-for="o in q.options"
                        :key="o.id"
                        type="button"
                        class="choice-tag el-check-tag el-check-tag--primary"
                        :class="{ 'is-checked': selections[q.question_id] === o.id }"
                        :aria-pressed="selections[q.question_id] === o.id"
                        :aria-label="`${q.text}：${o.label}`"
                        @click="toggleOption(q.question_id, o.id)"
                      >{{ o.label }}</button>
                    </div>
                  </div>
                </div>
              </div>
              <div class="clarification-hint">
                点击上方选项后提交答案（本轮继续，自动继承上下文）；也可在下方输入框重新描述问题。例如：<br/>
                <code>按实付金额(元)合计，统计 2026 年 8 月各业务大类的销售数量</code>
              </div>
              <div class="clarification-actions">
                <el-button
                  v-if="clarificationNeedsRelation"
                  size="small"
                  @click="goDeclareRelation"
                >去声明关联</el-button>
                <el-button
                  type="primary"
                  size="small"
                  :disabled="!hasSelection || run.busy"
                  :loading="run.busy"
                  @click="submitSelections"
                >提交答案</el-button>
              </div>
            </template>
          </el-alert>
        </div>

        <!-- 空结果提示 -->
        <div v-if="run.state === 'EMPTY'" class="empty-result">
          <el-alert
            title="无符合条件的数据"
            type="info"
            show-icon
            :closable="false"
            description="未生成图表和分析结论。你可以修改时间范围或过滤条件后重试。"
          />
        </div>

        <!-- 推荐问题（FR-025）：首轮空闲态展示，点击即提交 -->
        <div v-if="showSuggestions" class="suggestion-area">
          <div class="suggestion-label">试试这样问：</div>
          <div class="suggestion-list">
            <el-button
              v-for="s in suggestions"
              :key="s.id"
              size="small"
              class="suggestion-item"
              @click="onSuggestionClick(s.text)"
            >
              {{ s.text }}
            </el-button>
          </div>
        </div>

        <!-- 输入区 -->
        <div class="input-area">
          <label for="analysis-question" class="question-input-label">分析问题</label>
          <el-input
            ref="questionInputRef"
            id="analysis-question"
            v-model="questionInput"
            type="textarea"
            :rows="2"
            aria-label="输入分析问题"
            placeholder="输入包含指标、时间和维度的问题，例如：近30天各渠道销售额"
            :disabled="!run.canSubmit"
            @compositionstart="questionComposing = true"
            @compositionend="questionComposing = false"
            @keydown="onQuestionKeydown"
          />
          <div class="context-reset-row">
            <el-checkbox v-model="inheritContext" :disabled="!run.canSubmit">
              继承上一轮的时间、渠道等查询条件
            </el-checkbox>
            <span class="muted-small">仅对下一次提问生效，历史记录仍保留</span>
          </div>
          <div class="input-actions">
            <span v-if="!run.canSubmit" class="muted-small">查询执行中，完成后可继续提问</span>
            <el-button
              type="primary"
              :loading="run.busy || run.polling"
              :disabled="!run.canSubmit || !ds.currentDatasetId"
              @click="onSubmit"
            >
              提交
            </el-button>
          </div>
        </div>
      </div>

      <!-- 右侧：结果区 -->
      <div class="result-col">
        <div v-if="run.state && (run.state === 'SUCCEEDED' || run.state === 'EMPTY')" class="result-header">
          <div class="result-title">结果</div>
          <div class="result-toolbar">
            <el-button link type="primary" @click="evidenceVisible = true">查看证据</el-button>
            <el-button
              link
              type="primary"
              aria-label="复制整表结果"
              :disabled="!run.result || run.result.empty"
              @click="handleCopy"
            >复制</el-button>
            <el-button link type="primary" :loading="exporting" @click="handleExport">导出</el-button>
            <span class="muted-small" :title="runCountSummary.detail">
              {{ runCountSummary.primary }}
              <span v-if="runCountSummary.detail"> · 详见结果提示</span>
            </span>
          </div>
        </div>

        <!-- 用户反馈（FR-053）：仅出结果终态可评价 -->
        <div v-if="rateable" class="feedback-bar">
          <template v-if="run.feedback && !editingFeedback">
            <span class="muted-small">已反馈：{{ feedbackLabel }}</span>
            <el-button link type="primary" @click="editingFeedback = true">修改</el-button>
          </template>
          <template v-else>
            <span class="muted-small">这个结果有用吗？</span>
            <el-button
              link type="success"
              :loading="feedbackSubmitting"
              @click="doSubmitFeedback('useful')"
            >有用</el-button>
            <el-button
              link type="danger"
              :loading="feedbackSubmitting"
              @click="reasonPickerVisible = true"
            >无用</el-button>
          </template>
        </div>

        <div v-if="rateable && reasonPickerVisible" class="feedback-reason">
          <div class="muted-small">
            选择无用原因（单选；不选也可以提交，将记为「未分类」）
          </div>
          <div class="feedback-reason-tags">
            <button
              v-for="r in REASON_OPTIONS"
              :key="r.value"
              type="button"
              class="choice-tag el-check-tag el-check-tag--primary"
              :class="{ 'is-checked': selectedReason === r.value }"
              :aria-pressed="selectedReason === r.value"
              @click="selectedReason = selectedReason === r.value ? '' : r.value"
            >{{ r.label }}</button>
          </div>
          <div class="feedback-reason-actions">
            <el-button
              size="small"
              type="primary"
              :loading="feedbackSubmitting"
              @click="doSubmitFeedback('useless', selectedReason || undefined)"
            >提交</el-button>
            <el-button size="small" @click="reasonPickerVisible = false">取消</el-button>
          </div>
        </div>

        <!-- FR-074：确定性程序摘要先行；AI 解读仅按需生成 -->
        <section
          v-if="showExplanationCard && run.runId"
          class="result-summary-card"
          aria-label="结果摘要"
        >
          <div class="result-summary-header">
            <span class="result-summary-title">结果摘要</span>
            <el-tag v-if="explanationReady" size="small" type="success" effect="plain">
              AI 解读
            </el-tag>
            <el-button
              v-else
              class="explanation-action"
              size="small"
              type="primary"
              plain
              :loading="run.explanation.loading"
              :disabled="run.explanation.loading"
              @click="handleExplanationAction"
            >
              {{ explanationActionText }}
            </el-button>
          </div>

          <template v-if="explanationReady">
            <p class="explanation-ai-summary">{{ run.explanation.data?.summary }}</p>
            <ul v-if="explanationObservations.length" class="explanation-observations">
              <li v-for="(observation, index) in explanationObservations" :key="`${index}-${observation}`">
                {{ observation }}
              </li>
            </ul>
          </template>
          <p v-else class="explanation-programmatic">
            {{ explanationProgrammatic }}
          </p>

          <div
            v-if="explanationShowWarning"
            class="explanation-warning"
            role="status"
            aria-live="polite"
          >
            <span>{{ explanationWarningTitle }}</span>
            <span class="explanation-warning-reason">{{ explanationUnavailableReason }}</span>
          </div>
          <div v-else-if="explanationReady" class="explanation-note">
            解读仅供参考，数字与口径请以表格和证据为准。
          </div>
        </section>

        <!-- 结果区页签（FR-042）：表格 / 图表 -->
        <el-tabs
          v-if="run.state === 'SUCCEEDED' && run.result"
          v-model="resultTab"
          class="result-tabs"
        >
          <el-tab-pane label="表格" name="table">
            <ResultTable :result="run.result" @copy-fallback="showCopyFallback" />
          </el-tab-pane>
          <el-tab-pane label="图表" name="chart">
            <ResultChart
              :run-id="run.runId"
              :events="run.events"
              @chart-change="currentChart = $event"
            />
          </el-tab-pane>
        </el-tabs>

        <div v-if="!run.state" class="result-empty">
          <el-empty description="等待你提交第一个问题。结果表格将在此展示，证据面板可查看口径与来源。">
          </el-empty>
        </div>

        <div v-if="run.state && run.state !== 'SUCCEEDED' && run.state !== 'EMPTY'" class="result-empty">
          <el-empty description="查询尚未完成或未产生可展示结果。"></el-empty>
        </div>
      </div>
    </div>

    <!-- 证据抽屉 -->
    <EvidencePanel
      v-if="run.evidence || run.state === 'SUCCEEDED' || run.state === 'EMPTY'"
      v-model:visible="evidenceVisible"
      :evidence="run.evidence"
      :run-id="run.runId"
      :state="run.state"
      :elapsed-ms="run.elapsedMs"
      :row-count="run.rowCount"
      :total-row-count="run.totalRowCount"
      :truncated="run.truncated"
    />

    <!-- 历史回看弹窗（FR-066 / DP-088）：该轮结果表格 + 来源与口径摘要 -->
    <el-dialog
      v-model="reviewVisible"
      :title="reviewTurn ? `第 ${reviewTurn.sequence} 轮：${reviewTurn.question}` : '历史回看'"
      width="min(720px, calc(100vw - 32px))"
    >
      <div v-if="reviewLoading" class="muted-small">加载中…</div>
      <template v-else-if="reviewTurn">
        <div class="muted-small" style="margin-bottom: 8px">
          状态：{{ stateLabel(reviewTurn.run?.state) }}
          <span v-if="reviewResult"> · {{ reviewCountSummary.primary }}</span>
          <span v-if="reviewCountSummary.detail">（{{ reviewCountSummary.detail }}）</span>
        </div>
        <ResultTable
          v-if="reviewResult && !reviewResult.empty"
          :result="reviewResult"
          @copy-fallback="showCopyFallback"
        />
        <el-empty
          v-else
          :description="reviewTurn.run?.result_available === false
            ? '该轮结果不可用（结果产物缺失）'
            : '该轮未产生表格结果'"
        />
        <section class="review-clarification" aria-label="历史澄清口径">
          <div class="history-title">问题与已确认口径</div>
          <p>原问题：{{ reviewTurn.question }}</p>
          <template v-if="reviewAnswers.length">
            <p v-for="(item, index) in reviewAnswers" :key="`${item.round}-${item.questionId}-${index}`">
              第 {{ item.round }} 轮 · {{ item.question }} <strong>{{ item.answer }}</strong>
            </p>
          </template>
          <p v-else class="muted-small">历史答案明细未登记；不会根据问题文本推测。</p>
        </section>
        <div v-if="reviewEvidence" class="review-evidence">
          <div class="history-title">来源与口径摘要</div>
          <ul class="review-evidence-list">
            <li>数据集：{{ reviewEvidence.dataset_name || reviewEvidence.dataset_id }}（数据版本 {{ reviewEvidence.data_version ?? '—' }}）</li>
            <li>提示词：{{ reviewEvidence.prompt_id }}@{{ reviewEvidence.prompt_version }}</li>
            <li>
              开始时间：{{ reviewStartedAt.text }}
              <span v-if="reviewStartedAt.status === 'beijing'">（北京时间）</span>
              · 分析总耗时（含模型理解与查询执行）{{ formatAnalysisDuration(reviewEvidence.duration_ms) }}
            </li>
            <li>实际时间范围：{{ reviewConditions.time }}</li>
            <li v-if="!reviewConditions.available">结构化过滤条件未登记，请查看执行 SQL。</li>
            <li v-else>实际过滤条件：{{ reviewConditions.filters.length ? reviewConditions.filters.join('；') : '无额外渠道等过滤' }}</li>
            <li>
              行数：{{ reviewCountSummary.primary }}
              <span v-if="reviewEvidence.matched_row_count != null">
                ；匹配/参与计算的输入记录数：{{ reviewEvidence.matched_row_count }}
              </span>
              <span v-if="reviewCountSummary.detail">；{{ reviewCountSummary.detail }}</span>
            </li>
          </ul>
        </div>
      </template>
    </el-dialog>

    <!-- 复制降级弹窗（FR-045 / Q3=A）：剪贴板不可用或失败时展示文本，打开即全选，手动 Ctrl+C -->
    <el-dialog v-model="copyFallbackVisible" title="手动复制" width="560px">
      <el-alert
        type="warning"
        show-icon
        :closable="false"
        :title="copyFallbackReason"
        style="margin-bottom: 8px"
      />
      <textarea
        ref="copyFallbackTextarea"
        class="copy-fallback-text"
        aria-label="待复制的结果文本"
        readonly
        :value="copyFallbackText"
      />
      <template #footer>
        <el-button type="primary" @click="copyFallbackVisible = false">关闭</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.analysis-page .dataset-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px 16px;
  padding: 12px 16px;
  background: #fff;
  border: 1px solid #ebeef5;
  border-radius: 6px;
  margin-bottom: 16px;
}
.dataset-select {
  flex: 0 1 320px;
  width: 320px;
  min-width: 0;
}
.dataset-bar .hint {
  flex: 1 1 220px;
  min-width: 0;
  line-height: 1.6;
}
.hint { font-size: 12px; color: #909399; }
.muted-small { font-size: 12px; color: #909399; }

/* UI-C13：会话头数据范围 + 关联数据集勾选区 */
.scope-text {
  margin-left: auto;
  font-size: 12px;
  color: #606266;
}
.session-history-panel {
  margin: 0 0 14px;
  padding: 14px 16px;
  border: 1px solid #dcdfe6;
  border-radius: 8px;
  background: #fff;
}
.session-history-head {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: baseline;
  margin-bottom: 10px;
  color: #606266;
  font-size: 13px;
}
.session-history-head strong { color: #1f2d3d; font-size: 14px; }
.session-history-list { display: grid; gap: 8px; }
.session-history-item {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  width: 100%;
  padding: 10px 12px;
  border: 1px solid #ebeef5;
  border-radius: 6px;
  background: #f8fafc;
  color: #303133;
  text-align: left;
  cursor: pointer;
}
.session-history-item:hover:not(:disabled) { border-color: #409eff; background: #ecf5ff; }
.session-history-item:disabled { cursor: wait; opacity: 0.65; }
.session-history-question { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.session-history-meta { flex: 0 0 auto; color: #909399; font-size: 12px; }
@media (max-width: 760px) {
  .session-history-item { flex-direction: column; gap: 6px; }
}

.scope-panel {
  background: #fff;
  border: 1px solid #ebeef5;
  border-radius: 6px;
  padding: 12px 16px;
  margin-bottom: 16px;
  transition: background-color 0.3s ease, border-color 0.3s ease;
}
.scope-panel.scope-flash {
  background: #ecf5ff;
  border-color: #409eff;
}
.scope-title {
  font-size: 13px;
  font-weight: 600;
  color: #1f2d3d;
  margin-bottom: 8px;
}
.scope-options {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.scope-option {
  display: flex;
  align-items: baseline;
  gap: 8px;
  margin-right: 16px;
  height: auto;
}
.scope-option-name { font-size: 13px; color: #1f2d3d; }
.scope-option-desc { font-size: 12px; color: #909399; }
.scope-limit-hint {
  margin-top: 4px;
  font-size: 12px;
  color: #e6a23c;
}
.scope-empty {
  font-size: 13px;
  color: #909399;
}

.main-grid {
  display: grid;
  grid-template-columns: 1fr;
  gap: 16px;
}
/* 防止结果表格把网格列撑宽导致整页横向截断 */
.main-grid > * { min-width: 0; }
@media (max-width: 1000px) {
  .main-grid { grid-template-columns: 1fr; }
}

.conversation-col { display: flex; flex-direction: column; gap: 12px; }

.question {
  background: #ecf5ff;
  border-left: 3px solid #409eff;
  padding: 10px 12px;
  border-radius: 4px;
}
.question-label { font-size: 12px; color: #909399; margin-bottom: 2px; }
.question-text { font-size: 14px; color: #1f2d3d; }
.confirmed-context-card,
.review-clarification {
  margin-top: 10px;
  padding: 10px 12px;
  border: 1px solid #e4e7ed;
  border-radius: 6px;
  background: #fafafa;
  color: #606266;
  font-size: 13px;
  line-height: 1.7;
}
.confirmed-context-card h4 {
  margin: 0 0 4px;
  color: #303133;
  font-size: 13px;
}
.confirmed-context-card p,
.review-clarification p { margin: 2px 0; }
.confirmed-answer strong { color: #1d3f73; }

/* 推荐问题（FR-025） */
.suggestion-area {
  background: #f4f4f5;
  border: 1px dashed #dcdfe6;
  border-radius: 6px;
  padding: 10px 12px;
}
.suggestion-label { font-size: 12px; color: #909399; margin-bottom: 6px; }
.suggestion-list { display: flex; flex-wrap: wrap; gap: 8px; }
.suggestion-item { margin-left: 0; }

.input-area {
  background: #fff;
  border: 1px solid #ebeef5;
  border-radius: 6px;
  padding: 12px;
}
.question-input-label {
  display: block;
  margin-bottom: 6px;
  color: #606266;
  font-size: 13px;
  font-weight: 600;
}
.context-reset-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 4px 12px;
  margin-top: 6px;
}
.context-reset-row .el-checkbox { height: auto; white-space: normal; }
.input-actions {
  display: flex; justify-content: flex-end; align-items: center; gap: 12px;
  margin-top: 8px;
}

.result-col {
  background: #fff;
  border: 1px solid #ebeef5;
  border-radius: 6px;
  padding: 16px;
  min-height: 400px;
  display: flex;
  flex-direction: column;
}
.result-header {
  display: flex; justify-content: space-between; align-items: center;
  flex-wrap: wrap;
  gap: 8px 12px;
  margin-bottom: 12px;
  padding-bottom: 8px;
  border-bottom: 1px solid #ebeef5;
}
.result-title { font-weight: 600; color: #1f2d3d; overflow-wrap: anywhere; }
.result-toolbar { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 12px; }
.result-empty { flex: 1; display: flex; align-items: center; justify-content: center; }

.feedback-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 0 10px;
  border-bottom: 1px solid #ebeef5;
  margin-bottom: 10px;
}
.feedback-reason {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px 12px;
  background: #f5f7fa;
  border: 1px solid #ebeef5;
  border-radius: 6px;
  margin-bottom: 10px;
}
.feedback-reason-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.feedback-reason-tags .el-check-tag { cursor: pointer; user-select: none; }
.feedback-reason-actions { display: flex; gap: 8px; }

/* FR-074：紧凑结果摘要，仅占表格上方一行信息区，不挤压既有结果布局 */
.result-summary-card {
  min-width: 0;
  margin-bottom: 10px;
  padding: 10px 12px;
  background: #f8fafc;
  border: 1px solid #ebeef5;
  border-radius: 6px;
}
.result-summary-header {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px 8px;
  min-width: 0;
}
.result-summary-title {
  font-size: 13px;
  font-weight: 600;
  color: #1f2d3d;
}
.explanation-action { margin-left: auto; }
.explanation-programmatic,
.explanation-ai-summary {
  margin: 6px 0 0;
  font-size: 13px;
  line-height: 1.65;
  color: #606266;
  overflow-wrap: anywhere;
}
.explanation-ai-summary { color: #1f2d3d; }
.explanation-observations {
  margin: 6px 0 0;
  padding-left: 18px;
  color: #606266;
  font-size: 12px;
  line-height: 1.7;
}
.explanation-observations li { overflow-wrap: anywhere; }
.explanation-warning {
  display: flex;
  flex-direction: column;
  gap: 2px;
  margin-top: 8px;
  padding: 7px 9px;
  background: #fdf6ec;
  border-radius: 4px;
  color: #b88230;
  font-size: 12px;
  line-height: 1.6;
}
.explanation-warning-reason { color: #909399; overflow-wrap: anywhere; }
.explanation-note {
  margin-top: 6px;
  color: #909399;
  font-size: 12px;
  line-height: 1.5;
}
@media (max-width: 560px) {
  .result-summary-card { padding: 9px 10px; }
  .explanation-action { margin-left: 0; }
}

.empty-result { margin-top: 8px; }

.clarification-card { margin-top: 8px; }
.clarification-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 12px;
}
.clarification-item {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  font-size: 13px;
  color: #606266;
  line-height: 1.6;
}
.clarification-item .el-icon {
  color: #e6a23c;
  margin-top: 2px;
  flex-shrink: 0;
}
.clarification-question { display: flex; flex-direction: column; gap: 6px; }
.clarification-options { display: flex; flex-wrap: wrap; gap: 6px; }
.clarification-options .el-check-tag { cursor: pointer; user-select: none; }
.clarification-actions { margin-top: 10px; }
.clarification-hint {
  font-size: 12px;
  color: #909399;
  line-height: 1.8;
}
.clarification-hint code {
  background: #f5f7fa;
  padding: 2px 6px;
  border-radius: 3px;
  font-size: 12px;
}
.copy-fallback-text {
  width: 100%;
  height: 220px;
  box-sizing: border-box;
  padding: 8px;
  font-family: monospace;
  font-size: 12px;
  line-height: 1.6;
  border: 1px solid #dcdfe6;
  border-radius: 4px;
  resize: vertical;
}

/* DP-088：历史记录面板 + 历史回看 */
.history-panel {
  border: 1px solid #ebeef5;
  border-radius: 6px;
  margin-bottom: 12px;
  background: #fafafa;
}
.history-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  width: 100%;
  padding: 6px 12px;
  border: 0;
  background: transparent;
  font-family: inherit;
  text-align: left;
  cursor: pointer;
  border-radius: 6px 6px 0 0;
}
.history-header:focus-visible,
.history-item:focus-visible {
  outline: 2px solid var(--el-color-primary);
  outline-offset: -2px;
}
.history-title {
  font-size: 13px;
  font-weight: 600;
  color: #606266;
}
.history-list {
  border-top: 1px solid #ebeef5;
}
.history-item {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 6px 12px;
  border: 0;
  background: transparent;
  font-family: inherit;
  text-align: left;
  color: inherit;
  cursor: pointer;
  font-size: 13px;
}
.history-item:hover {
  background: #f0f2f5;
}
.history-seq {
  color: #909399;
  flex-shrink: 0;
}
.history-question {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: #303133;
}
.choice-tag {
  font-family: inherit;
}
.choice-tag:focus-visible {
  outline: 2px solid var(--el-color-primary);
  outline-offset: 2px;
}
.review-evidence {
  margin-top: 12px;
}
.review-evidence-list {
  margin: 6px 0 0;
  padding-left: 18px;
  font-size: 12px;
  color: #606266;
  line-height: 1.8;
}
</style>
