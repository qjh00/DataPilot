<script setup lang="ts">
/**
 * DP-017：执行记录列表页。
 * 筛选（状态/数据集/关键词）+ 表格 + 分页 + 点击复制 run_id。
 * 详情复用既有 GET /runs/{id}/result + /evidence，MVP 不新开详情路由。
 */

import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import RunStatusBadge from '../components/RunStatusBadge.vue'
import client from '../api/client'
import { listDatasets, type DatasetSummary } from '../api/datasets'
import { FEEDBACK_REASON_LABELS } from '../api/runs'
import { getLocalDateTimePresentation } from '../utils/dateTime'
import {
  auditDownloadUrl,
  createAuditExport,
  type AuditExportResult,
} from '../api/exports'

interface RunItem {
  run_id: string
  state: string
  dataset_id: string | null
  started_at: string
  completed_at: string | null
  duration_ms: number | null
  row_count: number | null
  total_row_count: number | null
  truncated: number | null
  error_code: string | null
  error_detail: string | null
  question: string | null
  feedback_rating: string | null
  feedback_reason: string | null
}

interface RunsResponse {
  total: number
  limit: number
  offset: number
  items: RunItem[]
}

type DatasetOption = Pick<DatasetSummary, 'dataset_id' | 'name'>

function datasetName(datasetId: string | null): string {
  if (!datasetId) return '-'
  return datasets.value.find((d) => d.dataset_id === datasetId)?.name
    ?? `${datasetId.slice(0, 12)}…`
}

const stateFilter = ref<string>('')
const datasetFilter = ref<string>('')
const keywordFilter = ref<string>('')
const loading = ref(false)
const loadError = ref('')
const items = ref<RunItem[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(10)
const datasets = ref<DatasetOption[]>([])

const stateOptions = [
  { value: '', label: '全部状态' },
  { value: 'SUCCEEDED', label: '成功' },
  { value: 'EMPTY',     label: '空结果' },
  { value: 'REFUSED',   label: '拒答' },
  { value: 'TIMED_OUT', label: '超时' },
  { value: 'FAILED',    label: '失败' },
  { value: 'CREATED',   label: '运行中' },
]

async function loadDatasets() {
  try {
    datasets.value = await listDatasets()
  } catch {
    // 筛选选项加载失败不阻断执行记录；数据集名称保留内部 ID 降级展示。
    datasets.value = []
  }
}

async function loadRuns() {
  loading.value = true
  loadError.value = ''
  try {
    const params: Record<string, unknown> = {
      limit: pageSize.value,
      offset: (page.value - 1) * pageSize.value,
    }
    if (stateFilter.value) params.state = stateFilter.value
    if (datasetFilter.value) params.dataset_id = datasetFilter.value
    if (keywordFilter.value.trim()) params.keyword = keywordFilter.value.trim()

    const res = await client.get('/api/v1/runs', { params })
    const body = res.data as RunsResponse
    items.value = body.items
    total.value = body.total
  } catch (err: any) {
    loadError.value = err?.message || '加载执行记录失败'
    ElMessage.error(loadError.value)
  } finally {
    loading.value = false
  }
}

function applyFilter() {
  page.value = 1
  loadRuns()
}

function onKeywordEnter(event: KeyboardEvent) {
  if (event.isComposing || event.keyCode === 229) return
  applyFilter()
}

function resetFilter() {
  stateFilter.value = ''
  datasetFilter.value = ''
  keywordFilter.value = ''
  applyFilter()
}

function formatDuration(ms: number | null): string {
  if (ms == null) return '-'
  if (ms < 1000) return `${ms}ms`
  return `${(ms / 1000).toFixed(2)}s`
}

function formatTime(iso: string | null): string {
  return getLocalDateTimePresentation(iso).text
}

// DP-045：FR-053 反馈列展示
function feedbackLabel(row: RunItem): string {
  if (!row.feedback_rating) return '-'
  if (row.feedback_rating === 'useful') return '有用'
  const reason = FEEDBACK_REASON_LABELS[row.feedback_reason ?? 'unclassified'] ?? '未分类'
  return `无用 · ${reason}`
}

async function copyRunId(runId: string) {
  try {
    await navigator.clipboard.writeText(runId)
    ElMessage.success('运行 ID 已复制')
  } catch {
    ElMessage.warning('复制失败，请手动选择')
  }
}

// ---------------------------------------------------------------------------
// DP-076（FR-054）：审计导出（近 7 天 / 近 30 天 / 自定义时间范围）
// ---------------------------------------------------------------------------

const rangePreset = ref<'7d' | '30d' | 'custom'>('30d')
const customRange = ref<[Date, Date] | null>(null)
const exporting = ref(false)
const auditResult = ref<AuditExportResult | null>(null)

function computeRange(): { start: string; end: string } | null {
  const now = new Date()
  if (rangePreset.value === 'custom') {
    if (!customRange.value || customRange.value.length !== 2) return null
    return {
      start: customRange.value[0].toISOString(),
      end: customRange.value[1].toISOString(),
    }
  }
  const days = rangePreset.value === '7d' ? 7 : 30
  const start = new Date(now.getTime() - days * 24 * 3600 * 1000)
  return { start: start.toISOString(), end: now.toISOString() }
}

async function exportAudit() {
  const range = computeRange()
  if (!range) {
    ElMessage.warning('请先选择自定义时间范围')
    return
  }
  exporting.value = true
  try {
    auditResult.value = await createAuditExport(range.start, range.end)
    ElMessage.success(`审计记录已导出（${auditResult.value.run_count} 条执行记录）`)
  } catch (err: any) {
    ElMessage.error(err?.message || '导出失败')
  } finally {
    exporting.value = false
  }
}

onMounted(() => {
  loadDatasets()
  loadRuns()
})
</script>

<template>
  <div class="run-history">
    <h2>执行记录</h2>

    <!-- 筛选栏 -->
    <div class="filter-bar">
      <el-select v-model="stateFilter" placeholder="状态" clearable size="default" style="width: 140px">
        <el-option v-for="o in stateOptions" :key="o.value" :value="o.value" :label="o.label" />
      </el-select>
      <el-select v-model="datasetFilter" placeholder="数据集" clearable size="default" style="width: 180px">
        <el-option v-for="d in datasets" :key="d.dataset_id" :value="d.dataset_id" :label="d.name" />
      </el-select>
      <el-input
        v-model="keywordFilter"
        placeholder="搜索问题 / SQL"
        clearable
        size="default"
        style="width: 220px"
        @keydown.enter="onKeywordEnter"
      />
      <el-button type="primary" @click="applyFilter">查询</el-button>
      <el-button @click="resetFilter">重置</el-button>
    </div>

    <!-- DP-076：审计导出 -->
    <div class="export-bar">
      <span class="export-label">导出审计记录：</span>
      <el-radio-group v-model="rangePreset" size="default">
        <el-radio-button value="7d">近 7 天</el-radio-button>
        <el-radio-button value="30d">近 30 天</el-radio-button>
        <el-radio-button value="custom">自定义</el-radio-button>
      </el-radio-group>
      <el-date-picker
        v-if="rangePreset === 'custom'"
        v-model="customRange"
        type="datetimerange"
        range-separator="至"
        start-placeholder="开始时间"
        end-placeholder="结束时间"
        size="default"
      />
      <el-button type="success" :loading="exporting" @click="exportAudit">导出</el-button>
      <template v-if="auditResult">
        <a class="dl-link" :href="auditDownloadUrl(auditResult.json_file)" :download="auditResult.json_file">
          下载 JSON
        </a>
        <a class="dl-link" :href="auditDownloadUrl(auditResult.csv_file)" :download="auditResult.csv_file">
          下载 CSV
        </a>
        <span class="muted">
          共 {{ auditResult.run_count }} 条执行记录、{{ auditResult.metric_revision_count }} 条指标变更
        </span>
      </template>
    </div>

    <el-result
      v-if="loadError && !loading"
      class="load-error"
      icon="error"
      title="执行记录加载失败"
      :sub-title="loadError"
    >
      <template #extra>
        <el-button type="primary" @click="loadRuns">重试</el-button>
      </template>
    </el-result>

    <!-- 表格 -->
    <el-table
      v-else
      :data="items"
      v-loading="loading"
      stripe
      border
      style="width: 100%; margin-top: 12px"
      :empty-text="keywordFilter || stateFilter || datasetFilter ? '没有符合筛选条件的执行记录' : '暂无执行记录'"
    >
      <el-table-column label="状态" width="90" align="center">
        <template #default="{ row }">
          <RunStatusBadge :state="row.state" />
        </template>
      </el-table-column>
      <el-table-column prop="question" label="问题" min-width="260" show-overflow-tooltip>
        <template #default="{ row }">
          <span v-if="row.question">{{ row.question }}</span>
          <span v-else class="muted">-</span>
        </template>
      </el-table-column>
      <el-table-column prop="dataset_id" label="数据集" min-width="160" show-overflow-tooltip>
        <template #default="{ row }">
          <span :title="row.dataset_id ?? undefined">{{ datasetName(row.dataset_id) }}</span>
        </template>
      </el-table-column>
      <el-table-column label="行数" width="100" align="right">
        <template #default="{ row }">
          <span>{{ row.row_count ?? '-' }}</span>
        </template>
      </el-table-column>
      <el-table-column label="耗时" width="90" align="center">
        <template #default="{ row }">{{ formatDuration(row.duration_ms) }}</template>
      </el-table-column>
      <el-table-column label="反馈" width="130" align="center">
        <template #default="{ row }">
          <span v-if="row.feedback_rating" :class="row.feedback_rating === 'useful' ? 'fb-useful' : 'fb-useless'">
            {{ feedbackLabel(row) }}
          </span>
          <span v-else class="muted">-</span>
        </template>
      </el-table-column>
      <el-table-column label="开始时间（北京时间）" width="200">
        <template #default="{ row }">{{ formatTime(row.started_at) }}</template>
      </el-table-column>
      <el-table-column label="操作" width="90" align="center" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" size="small" @click="copyRunId(row.run_id)">复制 ID</el-button>
        </template>
      </el-table-column>
    </el-table>

    <!-- 分页 -->
    <div v-if="!loadError" class="pagination">
      <el-pagination
        v-model:current-page="page"
        v-model:page-size="pageSize"
        :total="total"
        :page-sizes="[10, 20, 50]"
        layout="total, sizes, prev, pager, next"
        @current-change="loadRuns"
        @size-change="applyFilter"
      />
    </div>
  </div>
</template>

<style scoped>
.run-history h2 { margin: 0 0 16px; font-size: 16px; color: #1f2d3d; }
.filter-bar {
  display: flex; gap: 8px; flex-wrap: wrap;
}
.pagination {
  display: flex; justify-content: flex-end;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 16px;
}
.pagination :deep(.el-pagination) {
  flex-wrap: wrap;
  row-gap: 8px;
}
.load-error {
  margin-top: 12px;
  background: #fff;
  border: 1px solid #ebeef5;
  border-radius: 6px;
}
.export-bar {
  display: flex; align-items: center; gap: 10px; flex-wrap: wrap;
  margin-top: 12px; padding: 10px 12px;
  background: #f5f7fa; border-radius: 6px;
}
.export-label { font-size: 13px; color: #606266; }
.dl-link { font-size: 13px; color: #409eff; text-decoration: none; }
.dl-link:hover { text-decoration: underline; }
.muted { color: #c0c4cc; }
.fb-useful { color: #67c23a; font-size: 12px; }
.fb-useless { color: #f56c6c; font-size: 12px; }
.truncated-tag {
  margin-left: 4px; font-size: 11px; color: #e6a23c;
}
</style>
