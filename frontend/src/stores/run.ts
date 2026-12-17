/**
 * 运行 store：提交问题 → 轮询 run → 结果/证据缓存。
 *
 * 重要设计约束（来自架构文档）：
 * - 前端不能自行把 EXECUTING 改成 SUCCEEDED，只能应用服务端返回的状态。
 * - 轮询间隔 1s；终态（SUCCEEDED/EMPTY/REFUSED/TIMED_OUT/FAILED）自动停止。
 * - 同一 session + 正在运行的 run 期间禁用重复提交。
 */
import { defineStore } from 'pinia'
import { ref, computed, watch } from 'vue'
import {
  getRun,
  getRunResult,
  getRunEvidence,
  getRunExplanation,
  generateRunExplanation,
  submitClarification as apiSubmitClarification,
  type ClarifyAnswer,
  type RunState,
  type RunStateResponse,
  type RowCountContractFields,
  type ResultView,
  type EvidenceView,
  type ClarificationView,
  type FeedbackRecord,
  type ExplanationView,
  type RunExplanationResponse,
  type RunExplanationStatus,
} from '../api/runs'
import { submitTurn as apiSubmitTurn } from '../api/sessions'
import { DataPilotApiError } from '../api/client'
import { useSessionStore } from './session'

const TERMINAL_STATES: ReadonlySet<RunState> = new Set([
  'SUCCEEDED',
  'EMPTY',
  'REFUSED',
  'TIMED_OUT',
  'FAILED',
  'PENDING_CLARIFICATION',
])

export interface ExplanationState {
  status: RunExplanationStatus | null
  data: ExplanationView | null
  programmaticSummary: string
  reason: string | null
  loading: boolean
  /** loading 的具体动作：true=POST 生成/重试，false=GET 读取。 */
  generating: boolean
  error: string | null
}

function createEmptyExplanation(): ExplanationState {
  return {
    status: null,
    data: null,
    programmaticSummary: '',
    reason: null,
    loading: false,
    generating: false,
    error: null,
  }
}

export const useRunStore = defineStore('run', () => {
  const runId = ref<string | null>(null)
  const question = ref<string | null>(null)
  const state = ref<RunState | null>(null)
  const elapsedMs = ref<number | null>(null)
  const rowCount = ref<number | null>(null)
  const totalRowCount = ref<number | null>(null)
  const truncated = ref<boolean | null>(null)
  const rowCountContract = ref<RowCountContractFields>({})
  const error = ref<{ code: string; message: string } | null>(null)
  const events = ref<RunStateResponse['events']>([])

  const result = ref<ResultView | null>(null)
  const evidence = ref<EvidenceView | null>(null)
  const clarification = ref<ClarificationView | null>(null)
  const feedback = ref<FeedbackRecord | null>(null) // DP-045：FR-053

  // FR-074：AI 解读按需读取/生成，与查询主状态和 apiError 隔离，
  // 解读失败不影响表格、图表、证据、导出和反馈。
  const explanation = ref<ExplanationState>(createEmptyExplanation())

  const polling = ref(false)
  const busy = ref(false) // 提交中或轮询中
  const apiError = ref<string | null>(null)
  const apiErrorStatus = ref<number | null>(null)

  let _pollTimer: number | null = null
  // 提交/澄清也纳入生命周期序号：reset、切换 run 或退出后，旧请求不得回写。
  let _lifecycleSeq = 0
  let _pollSeq = 0
  let _explanationRequestSeq = 0

  // 覆盖所有 runId 变更路径（含外部 reset 与新一轮提交），防止旧 run 响应串入。
  watch(runId, () => clearExplanation(), { flush: 'sync' })

  const isTerminal = computed(() => state.value ? TERMINAL_STATES.has(state.value) : false)
  const canSubmit = computed(() => !busy.value && !polling.value)

  function clearExplanation() {
    // 序号同时使旧 run 与同一 run 的旧请求失效；请求结束后不得再写状态。
    _explanationRequestSeq += 1
    explanation.value = createEmptyExplanation()
  }

  function isCurrentExplanationRequest(rid: string, seq: number): boolean {
    return runId.value === rid && _explanationRequestSeq === seq
  }

  function applyExplanationResponse(resp: RunExplanationResponse) {
    explanation.value = {
      status: resp.status,
      data: resp.explanation,
      programmaticSummary: resp.programmatic_summary || '',
      reason: resp.reason_code ?? null,
      loading: true, // 由请求收尾统一置 false，避免响应与收尾之间出现重复点击窗口
      generating: explanation.value.generating,
      error: null,
    }
  }

  function explanationErrorMessage(e: unknown, fallback: string): string {
    const err = e as DataPilotApiError
    return err?.message || fallback
  }

  /** 只读加载当前 run 的解释；runId 已切换或已有请求时不发起/不写入。 */
  async function loadExplanation(rid: string): Promise<boolean> {
    if (runId.value !== rid || explanation.value.loading) return false
    const seq = ++_explanationRequestSeq
    explanation.value = {
      ...explanation.value,
      loading: true,
      generating: false,
      error: null,
    }
    try {
      const resp = await getRunExplanation(rid)
      if (!isCurrentExplanationRequest(rid, seq)) return false
      if (resp.run_id !== rid) throw new Error('解释响应与当前运行不一致')
      applyExplanationResponse(resp)
      return true
    } catch (e) {
      if (!isCurrentExplanationRequest(rid, seq)) return false
      explanation.value = {
        ...explanation.value,
        error: explanationErrorMessage(e, 'AI 解读状态读取失败'),
      }
      return false
    } finally {
      if (isCurrentExplanationRequest(rid, seq)) {
        explanation.value.loading = false
        explanation.value.generating = false
      }
    }
  }

  /** 生成或重试当前 run 的解释；loading 期间重复调用直接忽略。 */
  async function generateExplanation(rid: string): Promise<boolean> {
    if (runId.value !== rid || explanation.value.loading) return false
    const seq = ++_explanationRequestSeq
    explanation.value = {
      ...explanation.value,
      loading: true,
      generating: true,
      error: null,
    }
    try {
      const resp = await generateRunExplanation(rid)
      if (!isCurrentExplanationRequest(rid, seq)) return false
      if (resp.run_id !== rid) throw new Error('解释响应与当前运行不一致')
      applyExplanationResponse(resp)
      return true
    } catch (e) {
      if (!isCurrentExplanationRequest(rid, seq)) return false
      const err = e as DataPilotApiError
      // 请求级失败也按可重试的不可用处理；保留已有程序摘要，不清空结果。
      // 409 多为结果产物失效或状态刚变化，reason/error 保留后端原因。
      explanation.value = {
        ...explanation.value,
        status: 'unavailable',
        data: null,
        reason: err?.code || 'request_failed',
        error: explanationErrorMessage(e, 'AI 解读生成失败，请重试'),
      }
      return false
    } finally {
      if (isCurrentExplanationRequest(rid, seq)) {
        explanation.value.loading = false
        explanation.value.generating = false
      }
    }
  }

  async function submitQuestion(questionText: string, inheritContext = false) {
    const lifecycle = ++_lifecycleSeq
    const sess = useSessionStore()
    const sid = sess.sessionId
    if (!sid) {
      apiError.value = '请先在数据集页面选择数据集并创建会话'
      return false
    }
    if (!questionText.trim()) {
      apiError.value = '问题不能为空'
      return false
    }
    if (!canSubmit.value) return false

    // 清理上一轮
    stopPolling()
    runId.value = null
    state.value = null
    result.value = null
    evidence.value = null
    clarification.value = null
    feedback.value = null
    error.value = null
    events.value = []
    apiError.value = null
    clearExplanation()

    busy.value = true
    question.value = questionText
    // 兼容非安全上下文（如 http + 局域网 IP 访问）：crypto.randomUUID 仅安全上下文可用，
    // 缺失时用随机串兜底，避免提交链路直接崩溃（2026-12-09 伴随缺陷修复，见 decision-log）
    const clientTurnId =
      typeof crypto !== 'undefined' && 'randomUUID' in crypto
        ? crypto.randomUUID()
        : `turn-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`
    try {
      const res = await apiSubmitTurn(sid, questionText, clientTurnId, inheritContext)
      if (lifecycle !== _lifecycleSeq || sid !== sess.sessionId) return false
      runId.value = res.run_id
      // 后端 submit_turn 同步执行编排，可能在这个调用返回前已经到达终态
      // 所以立即查一次真实状态
      await pollOnce()
      if (lifecycle !== _lifecycleSeq || runId.value !== res.run_id) return false
      if (!isTerminal.value) {
        startPolling()
      }
      return true
    } catch (e) {
      if (lifecycle !== _lifecycleSeq) return false
      const err = e as DataPilotApiError
      apiError.value = err.message ?? '提交问题失败'
      apiErrorStatus.value = typeof err.http_status === 'number' ? err.http_status : null
      state.value = 'FAILED'
      return false
    } finally {
      if (lifecycle === _lifecycleSeq) busy.value = false
    }
  }

  /**
   * DP-089：结构化澄清应答（BR-080）。
   * 在同一 run 上恢复执行（不新建 run），成功后继续轮询同一 runId。
   */
  async function submitClarification(answers: ClarifyAnswer[]) {
    const rid = runId.value
    if (!rid) return false
    const lifecycle = ++_lifecycleSeq
    if (!answers.length) {
      apiError.value = '请先选择答案'
      return false
    }
    busy.value = true
    apiError.value = null
    try {
      await apiSubmitClarification(rid, answers)
      if (lifecycle !== _lifecycleSeq || runId.value !== rid) return false
      clarification.value = null // 卡片随状态切换隐藏，清掉旧问题
      await pollOnce()
      if (lifecycle !== _lifecycleSeq || runId.value !== rid) return false
      if (!isTerminal.value) {
        startPolling()
      }
      return true
    } catch (e) {
      if (lifecycle !== _lifecycleSeq) return false
      const err = e as DataPilotApiError
      apiError.value = err.message ?? '提交澄清答案失败'
      apiErrorStatus.value = typeof err.http_status === 'number' ? err.http_status : null
      return false
    } finally {
      if (lifecycle === _lifecycleSeq) busy.value = false
    }
  }

  async function pollOnce(): Promise<boolean> {
    const rid = runId.value
    if (!rid) return false
    const pollSeq = ++_pollSeq
    try {
      const resp = await getRun(rid)
      if (runId.value !== rid || pollSeq !== _pollSeq) return false
      const sessionStore = useSessionStore()
      const expectedSession = sessionStore.sessionId
      const expectedDataset = sessionStore.datasetId
      // 恢复/轮询必须精确绑定当前会话与数据集；缺失关联、旧/损坏响应均按
      // 冲突失败关闭，不能因字段为空而把他人或跨数据集结果载入当前页面。
      if (
        !expectedSession
        || !resp.session_id
        || resp.session_id !== expectedSession
        || !expectedDataset
        || !resp.dataset_id
        || resp.dataset_id !== expectedDataset
      ) {
        apiError.value = '运行记录与当前会话或数据集不匹配，请从历史记录重新打开'
        apiErrorStatus.value = 409
        state.value = null
        stopPolling()
        return false
      }
      apiErrorStatus.value = null
      if (typeof resp.question === 'string') question.value = resp.question
      state.value = resp.state
      elapsedMs.value = resp.elapsed_ms
      rowCount.value = resp.row_count
      totalRowCount.value = resp.total_row_count
      truncated.value = resp.truncated
      rowCountContract.value = {
        row_count_semantics_version: resp.row_count_semantics_version,
        matched_row_count: resp.matched_row_count,
        answer_total_row_count: resp.answer_total_row_count,
        answer_total_known: resp.answer_total_known,
        truncation_reason: resp.truncation_reason,
        hash_version: resp.hash_version,
        user_limit: resp.user_limit,
      }
      error.value = resp.error
      events.value = resp.events ?? []
      feedback.value = resp.feedback ?? null // DP-045：FR-053

      if (resp.state === 'PENDING_CLARIFICATION' && resp.clarification_json) {
        clarification.value = resp.clarification_json
      }

      if (resp.result_available && !result.value) {
        try {
          const nextResult = await getRunResult(rid)
          if (runId.value === rid) result.value = nextResult
        } catch {
          if (runId.value === rid) result.value = null
        }
      }
      if (resp.evidence_available && !evidence.value) {
        try {
          const nextEvidence = await getRunEvidence(rid)
          if (runId.value === rid) evidence.value = nextEvidence
        } catch {
          if (runId.value === rid) evidence.value = null
        }
      }
      return runId.value === rid
    } catch (e) {
      if (runId.value !== rid) return false
      const err = e as DataPilotApiError
      apiError.value = err.message ?? '轮询失败'
      apiErrorStatus.value = typeof err.http_status === 'number' ? err.http_status : null
      // 权限/不存在/会话不匹配不能靠定时重试恢复；网络与临时服务错误保留下一轮。
      if (err.http_status === 403 || err.http_status === 404 || err.http_status === 409) {
        stopPolling()
      }
      return false
    }
  }

  /** 刷新/历史恢复：绑定已有 run，绝不创建新 turn 或重新提交问题。 */
  async function restoreRun(rid: string, questionText?: string | null): Promise<boolean> {
    stopPolling()
    _lifecycleSeq += 1
    _pollSeq += 1
    apiErrorStatus.value = null
    busy.value = false
    runId.value = rid
    question.value = questionText ?? null
    state.value = null
    result.value = null
    evidence.value = null
    clarification.value = null
    feedback.value = null
    error.value = null
    events.value = []
    apiError.value = null
    clearExplanation()
    const ok = await pollOnce()
    if (!ok || runId.value !== rid) return false
    if (!isTerminal.value) startPolling()
    return true
  }

  function startPolling() {
    if (!runId.value) return
    stopPolling()
    polling.value = true
    _pollTimer = window.setInterval(async () => {
      await pollOnce()
      if (isTerminal.value) stopPolling()
    }, 1000)
  }

  function stopPolling() {
    if (_pollTimer != null) {
      window.clearInterval(_pollTimer)
      _pollTimer = null
    }
    polling.value = false
  }

  function reset() {
    stopPolling()
    _lifecycleSeq += 1
    _pollSeq += 1
    busy.value = false
    runId.value = null
    question.value = null
    state.value = null
    elapsedMs.value = null
    rowCount.value = null
    totalRowCount.value = null
    truncated.value = null
    rowCountContract.value = {}
    error.value = null
    events.value = []
    result.value = null
    evidence.value = null
    clarification.value = null
    feedback.value = null
    apiError.value = null
    apiErrorStatus.value = null
    clearExplanation()
  }

  return {
    // 状态
    runId, question, state, elapsedMs, rowCount, totalRowCount, truncated, rowCountContract, error, events,
    result, evidence, clarification, feedback, explanation, polling, busy, apiError, apiErrorStatus,
    // 计算
    isTerminal, canSubmit,
    // 动作
    submitQuestion, submitClarification, pollOnce, restoreRun, startPolling, stopPolling, reset,
    loadExplanation, generateExplanation,
  }
})
