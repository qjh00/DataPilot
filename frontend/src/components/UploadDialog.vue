<script setup lang="ts">
import { ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import type { UploadSession, WorksheetInfo } from '../api/uploads'
import { createUpload, getUpload, confirmUpload, listWorksheets, selectSheet } from '../api/uploads'
import { nextUploadPollFailure } from '../utils/uploadPolling'

const props = defineProps<{ visible: boolean }>()
const emit = defineEmits<{
  (e: 'update:visible', val: boolean): void
  (e: 'succeeded', datasetId: string): void
}>()

const file = ref<File | null>(null)
const uploading = ref(false)
const confirming = ref(false)
const selectingSheet = ref(false)
const session = ref<UploadSession | null>(null)
const uploadError = ref<string | null>(null)
const datasetName = ref('')
const pollingTimer = ref<number | null>(null)
const pollFailureCount = ref(0)
const pollStopped = ref(false)
const pollingUploadId = ref('')
const worksheets = ref<WorksheetInfo[]>([])
const selectedSheet = ref<string>('')
let pollSequence = 0

watch(() => props.visible, (v: boolean) => {
  if (v) {
    worksheets.value = []
    selectedSheet.value = ''
  }
})

function close() {
  pollSequence += 1
  if (pollingTimer.value) {
    window.clearTimeout(pollingTimer.value)
    pollingTimer.value = null
  }
  pollFailureCount.value = 0
  pollStopped.value = false
  pollingUploadId.value = ''
  file.value = null
  session.value = null
  uploadError.value = null
  worksheets.value = []
  selectedSheet.value = ''
  emit('update:visible', false)
}

async function handleFile(_file: unknown, uploadFiles: Array<{ raw?: File }>) {
  const first = uploadFiles?.[0]?.raw
  file.value = first ?? null
}

async function doUpload() {
  if (!file.value) {
    ElMessage.warning('请选择文件')
    return
  }
  uploading.value = true
  uploadError.value = null
  session.value = null
  try {
    const sess = await createUpload(file.value)
    session.value = sess
    datasetName.value = file.value.name.replace(/\.[^.]+$/, '')
    if (sess.status === 'awaiting_sheet_selection') {
      // 多工作表 Excel：停止轮询，等待用户选 sheet
      worksheets.value = await listWorksheets(sess.upload_id)
      if (worksheets.value.length > 0 && !selectedSheet.value) {
        // 默认选第一个可见的
        const firstVisible = worksheets.value.find(s => !s.hidden) ?? worksheets.value[0]
        selectedSheet.value = firstVisible.name
      }
    } else {
      startPolling(sess.upload_id)
    }
  } catch (e) {
    uploadError.value = (e as Error).message
  } finally {
    uploading.value = false
  }
}

async function doSelectSheet() {
  if (!session.value || !selectedSheet.value) return
  selectingSheet.value = true
  uploadError.value = null
  try {
    const sess = await selectSheet(session.value.upload_id, selectedSheet.value)
    session.value = sess
    startPolling(sess.upload_id)
  } catch (e) {
    uploadError.value = (e as Error).message
  } finally {
    selectingSheet.value = false
  }
}

function stopPollingTimer() {
  if (pollingTimer.value) {
    window.clearTimeout(pollingTimer.value)
    pollingTimer.value = null
  }
}

function startPolling(uploadId: string) {
  stopPollingTimer()
  pollSequence += 1
  pollingUploadId.value = uploadId
  pollFailureCount.value = 0
  pollStopped.value = false
  void pollOnce()
}

function reconnectPolling() {
  if (!pollingUploadId.value) return
  uploadError.value = null
  startPolling(pollingUploadId.value)
}

async function pollOnce() {
  const uploadId = pollingUploadId.value
  const sequence = pollSequence
  if (!uploadId || pollStopped.value) return
  try {
    const s = await getUpload(uploadId)
    if (sequence !== pollSequence || pollingUploadId.value !== uploadId) return
    pollFailureCount.value = 0
    session.value = s
    const terminal = ['ready', 'confirmed', 'failed']
    if (terminal.includes(s.status)) {
      stopPollingTimer()
      if (s.status === 'failed') {
        uploadError.value = s.error_detail ?? '解析失败'
      }
      return
    }
    pollingTimer.value = window.setTimeout(() => void pollOnce(), 800)
  } catch (e) {
    if (sequence !== pollSequence || pollingUploadId.value !== uploadId) return
    const decision = nextUploadPollFailure(pollFailureCount.value)
    pollFailureCount.value = decision.failureCount
    if (decision.action === 'stop') {
      pollStopped.value = true
      uploadError.value = '暂时无法获取解析状态。上传会话已保留，请恢复连接后点击“重新连接”；不要重复上传或创建数据集。'
      return
    }
    uploadError.value = `获取解析状态暂时失败（${decision.failureCount}/5），将自动重试…`
    pollingTimer.value = window.setTimeout(() => void pollOnce(), decision.delayMs)
  }
}

async function doConfirm() {
  if (!session.value) return
  if (!datasetName.value.trim()) {
    ElMessage.warning('请填写数据集名称')
    return
  }
  confirming.value = true
  uploadError.value = null
  try {
    const res = await confirmUpload(session.value.upload_id, datasetName.value.trim())
    emit('succeeded', res.dataset_id)
    close()
  } catch (e) {
    uploadError.value = (e as Error).message
  } finally {
    confirming.value = false
  }
}

function statusTag(status?: string) {
  switch (status) {
    case 'parsing': return { type: 'warning', text: '解析中' }
    case 'awaiting_sheet_selection': return { type: 'info', text: '请选择工作表' }
    case 'ready': return { type: 'success', text: '就绪，等待确认' }
    case 'confirmed': return { type: 'success', text: '已确认' }
    case 'failed': return { type: 'danger', text: '失败' }
    default: return { type: 'info', text: status ?? '' }
  }
}

function formatLabel(file?: File | null) {
  if (!file) return 'CSV / Excel'
  const ext = file.name.toLowerCase().split('.').pop()
  if (ext === 'xlsx' || ext === 'xlsm') return 'Excel'
  return 'CSV'
}

function formatSize(size: number) {
  if (size >= 1024 * 1024) return `${(size / 1024 / 1024).toFixed(2)} MB`
  return `${Math.max(0.1, size / 1024).toFixed(1)} KB`
}
</script>

<template>
  <el-dialog
    :model-value="props.visible"
    @update:model-value="(v: boolean) => emit('update:visible', v)"
    title="上传数据"
    width="680px"
    :close-on-click-modal="false"
  >
    <el-upload
      :auto-upload="false"
      :show-file-list="true"
      :limit="1"
      accept=".csv,.xlsx,.xlsm"
      :on-change="(file: unknown, list: Array<{ raw?: File }>) => handleFile(file, list)"
      drag
    >
      <el-icon class="el-icon--upload"><upload-filled /></el-icon>
      <div class="el-upload__text">
        将 CSV / Excel 文件拖到此处，或 <em>点击选择</em>
      </div>
      <template #tip>
        <div class="el-upload__tip">
          支持 CSV / .xlsx / .xlsm · 单文件 ≤20 MB · ≤100000 行 · Excel 宏不执行
        </div>
      </template>
    </el-upload>

    <div v-if="file" class="selected-file-card">
      <div class="selected-file-kicker">本次上传文件</div>
      <div class="selected-file-name" :title="file.name">{{ file.name }}</div>
      <div class="selected-file-meta">{{ formatLabel(file) }} · {{ formatSize(file.size) }}</div>
    </div>

    <!-- 多工作表选择 -->
    <div
      v-if="session?.status === 'awaiting_sheet_selection' && worksheets.length > 0"
      class="sheet-select"
    >
      <div class="section-title">Excel 含 {{ worksheets.length }} 个工作表，请选择目标：</div>
      <el-radio-group v-model="selectedSheet">
        <el-radio
          v-for="s in worksheets"
          :key="s.name"
          :value="s.name"
          class="sheet-option"
        >
          <span class="sheet-name">{{ s.name }}</span>
          <span class="sheet-meta muted-small">
            {{ s.row_count }} 行 · {{ s.column_count }} 列
            <span v-if="s.hidden" class="hidden-tag">[隐藏]</span>
          </span>
        </el-radio>
      </el-radio-group>
      <el-button
        type="primary"
        size="small"
        :loading="selectingSheet"
        :disabled="!selectedSheet"
        @click="doSelectSheet"
      >
        使用此工作表
      </el-button>
    </div>

    <div v-if="session && session.status !== 'awaiting_sheet_selection'" class="upload-status">
      <div class="row">
        <span>状态:</span>
        <el-tag :type="statusTag(session.status).type" size="small">
          {{ statusTag(session.status).text }}
        </el-tag>
        <el-tag v-if="session.format === 'excel' && session.sheet_name" size="small" type="info" class="sheet-tag">
          Sheet: {{ session.sheet_name }}
        </el-tag>
      </div>
      <div v-if="session.row_count != null" class="row muted-small">
        行数: {{ session.row_count }} · 列数: {{ session.column_count }}
      </div>
      <div v-if="session.error_detail" class="row error-msg">
        {{ session.error_detail }}
      </div>
    </div>

    <div v-if="uploadError" class="error-msg">
      {{ uploadError }}
      <el-button
        v-if="pollStopped && pollingUploadId"
        size="small"
        type="primary"
        plain
        class="reconnect-button"
        @click="reconnectPolling"
      >
        重新连接
      </el-button>
    </div>

    <div v-if="session?.status === 'ready'" class="confirm-form">
      <label class="dataset-name-label" for="upload-dataset-name">数据集名称</label>
      <el-input
        id="upload-dataset-name"
        v-model="datasetName"
        placeholder="请输入便于识别的数据集名称"
        maxlength="64"
      />
    </div>

    <template #footer>
      <el-button @click="close">取消</el-button>
      <el-button
        v-if="!session"
        type="primary"
        :disabled="!file"
        :loading="uploading"
        @click="doUpload"
      >
        开始校验解析
      </el-button>
      <el-button
        v-if="session?.status === 'ready'"
        type="primary"
        :loading="confirming"
        @click="doConfirm"
      >
        确认创建数据集
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.muted-small { font-size: 12px; color: #909399; }
.selected-file-card {
  margin: 14px 0 4px;
  padding: 14px 16px;
  border: 1px solid #b3d8ff;
  border-left: 4px solid #409eff;
  border-radius: 6px;
  background: #f0f7ff;
}
.selected-file-kicker { color: #5c6b7a; font-size: 12px; margin-bottom: 5px; }
.selected-file-name { color: #173f6b; font-size: 17px; font-weight: 700; line-height: 1.45; word-break: break-all; }
.selected-file-meta { color: #5c6b7a; font-size: 13px; margin-top: 5px; }
.reconnect-button { margin-left: 10px; }
.dataset-name-label { display: block; margin-bottom: 7px; color: #303133; font-size: 13px; font-weight: 600; }
.upload-status {
  background: #f5f7fa; padding: 8px 12px; border-radius: 4px; margin-top: 12px;
}
.upload-status .row { margin: 2px 0; }
.confirm-form { margin-top: 12px; }
.error-msg { color: #f56c6c; font-size: 13px; margin-top: 8px; }
.sheet-select {
  background: #ecf5ff; border: 1px solid #b3d8ff;
  padding: 12px 16px; border-radius: 4px; margin-top: 12px;
}
.section-title { font-size: 13px; font-weight: 600; margin-bottom: 8px; color: #409eff; }
.sheet-option { display: flex; align-items: baseline; gap: 8px; margin: 4px 0; }
.sheet-name { font-weight: 500; }
.sheet-meta { margin-left: 8px; }
.hidden-tag { color: #e6a23c; margin-left: 4px; }
.sheet-tag { margin-left: 6px; }
</style>
