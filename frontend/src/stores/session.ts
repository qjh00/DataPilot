/**
 * 会话 store：当前数据集 → 创建会话 → 当前会话。
 */
import { defineStore } from 'pinia'
import { ref } from 'vue'
import {
  createSession,
  getSession,
  getSessionScope,
  replaceSessionScope,
  type SessionScope,
  type SessionScopeJoined,
} from '../api/sessions'
import { useDatasetStore } from './dataset'

export const useSessionStore = defineStore('session', () => {
  const sessionId = ref<string | null>(null)
  const datasetId = ref<string | null>(null)
  const status = ref<string | null>(null)
  const loading = ref(false)
  const error = ref<string | null>(null)

  // DP-056：会话数据范围（UI-C13）
  const scope = ref<SessionScope | null>(null)
  const scopeLoading = ref(false)
  const scopeSaving = ref(false)
  const restoring = ref(false)
  /** 恢复期间禁止数据集 watcher 再创建新会话。 */
  const switching = ref(false)
  let restoreSequence = 0

  async function ensureSession(targetDatasetId?: string) {
    const ds = targetDatasetId ?? useDatasetStore().currentDatasetId
    if (!ds) {
      error.value = '请先选择数据集'
      return null
    }
    // 如果已在同一会话，直接返回
    if (sessionId.value && datasetId.value === ds && status.value === 'ACTIVE') {
      return sessionId.value
    }
    if (switching.value) return null
    loading.value = true
    error.value = null
    try {
      const res = await createSession(ds)
      sessionId.value = res.session_id
      datasetId.value = res.dataset_id
      status.value = res.status
      scope.value = null // 新会话：旧范围作废，由 loadScope 重新拉取
      return res.session_id
    } catch (e) {
      error.value = (e as Error).message
      return null
    } finally {
      loading.value = false
    }
  }

  /**
   * 恢复当前账号的历史会话。调用方负责清理当前 run/回看状态，
   * 并在返回 true 后加载该会话轮次。
   */
  async function resumeSession(targetSessionId: string): Promise<boolean> {
    const sequence = ++restoreSequence
    restoring.value = true
    switching.value = true
    error.value = null
    try {
      const detail = await getSession(targetSessionId)
      if (sequence !== restoreSequence) return false
      const datasetStore = useDatasetStore()
      if (!datasetStore.datasets.some((d) => d.dataset_id === detail.dataset_id)) {
        error.value = '该会话的数据集不存在或当前不可见'
        return false
      }
      if (datasetStore.currentDatasetId !== detail.dataset_id) {
        await datasetStore.selectDataset(detail.dataset_id)
      }
      if (datasetStore.currentDatasetId !== detail.dataset_id) return false
      sessionId.value = detail.session_id
      datasetId.value = detail.dataset_id
      status.value = detail.status
      scope.value = null
      return sequence === restoreSequence
    } catch (e) {
      error.value = (e as Error).message || '会话不存在或无权访问'
      return false
    } finally {
      if (sequence === restoreSequence) {
        switching.value = false
        restoring.value = false
      }
    }
  }

  /** 账号切换/退出时清空内存，避免下一账号看到上一账号的会话。 */
  function clearIdentity() {
    restoreSequence += 1
    reset()
  }

  /**
   * 拉取当前会话的数据范围。
   * 读取失败不阻断提问：按会话主数据集的单数据集口径展示（零迁移承诺）。
   */
  async function loadScope() {
    const sid = sessionId.value
    if (!sid) return null
    scopeLoading.value = true
    try {
      const nextScope = await getSessionScope(sid)
      if (sessionId.value !== sid) return null
      scope.value = nextScope
      return scope.value
    } catch {
      if (sessionId.value === sid) scope.value = null
      return null
    } finally {
      if (sessionId.value === sid) scopeLoading.value = false
    }
  }

  /**
   * 登记会话数据范围（整单替换，主数据集 = 当前会话数据集）。
   * 失败时把后端错误抛给调用方展示，不吞错误信息。
   */
  async function replaceScope(joined: SessionScopeJoined[]) {
    const sid = sessionId.value
    const primary = datasetId.value
    if (!sid || !primary) {
      throw new Error('请先选择数据集并创建会话')
    }
    scopeSaving.value = true
    try {
      scope.value = await replaceSessionScope(sid, {
        primary_dataset_id: primary,
        joined,
      })
      return scope.value
    } finally {
      scopeSaving.value = false
    }
  }

  function reset() {
    sessionId.value = null
    datasetId.value = null
    status.value = null
    error.value = null
    scope.value = null
  }

  return {
    sessionId,
    datasetId,
    status,
    loading,
    error,
    scope,
    scopeLoading,
    scopeSaving,
    restoring,
    switching,
    ensureSession,
    resumeSession,
    clearIdentity,
    loadScope,
    replaceScope,
    reset,
  }
})
