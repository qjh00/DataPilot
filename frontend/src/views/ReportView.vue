<script setup lang="ts">
/**
 * DP-111：周报/月报（FR-068）。
 * 三区块：生成表单（槽位匹配状态实时标注）/ 报告结果（指标卡·图表·解读·口径）/ 历史列表。
 * 确定性程序负责查询与组装；解读分「模型解读 / 模板文本（降级）」明确标注（BR 口径）。
 * 图表 PNG 为 attachment 响应，预览走 fetch blob，下载走直链。
 */
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { listDatasets, type DatasetSummary } from '../api/datasets'
import {
  artifactDownloadUrl,
  createReport,
  getReport,
  listReports,
  precheckSlots,
  type DateFieldCandidate,
  type PeriodType,
  type ReportDetail,
  type ReportListItem,
  type ReportSlotPrecheck,
} from '../api/reports'
import { DataPilotApiError } from '../api/client'
import { formatBeijingDateTime } from '../utils/dateTime'

// ---------------------------------------------------------------------------
// 表单状态
// ---------------------------------------------------------------------------
const datasets = ref<DatasetSummary[]>([])
const datasetId = ref<string>('')
const periodType = ref<PeriodType>('week')
const periodStart = ref<string>('')
const periodEnd = ref<string>('')
const timeFieldId = ref<string>('')
const dateFields = ref<DateFieldCandidate[]>([])
const slots = ref<ReportSlotPrecheck[]>([])
const selectedSlotIds = ref<string[]>([])
const generating = ref(false)
const prechecking = ref(false)

// 结果与历史
const report = ref<ReportDetail | null>(null)
const history = ref<ReportListItem[]>([])
const historyTotal = ref(0)
const loadingHistory = ref(false)
// PNG 预览：artifact_id → blob URL（attachment 响应无法直接 <img>）
const chartPreviews = ref<Record<string, string>>({})

const readyDatasets = computed(() => datasets.value.filter((d) => d.status === 'ready'))

// ---------------------------------------------------------------------------
// 默认周期：上一自然周（ISO 周，周一起）/ 上一自然月（与后端 previous_period 同口径）
// ---------------------------------------------------------------------------
function fmtDate(d: Date): string {
  const m = `${d.getMonth() + 1}`.padStart(2, '0')
  const day = `${d.getDate()}`.padStart(2, '0')
  return `${d.getFullYear()}-${m}-${day}`
}

function defaultPeriod(type: PeriodType): { start: string; end: string } {
  const today = new Date()
  if (type === 'week') {
    const dow = (today.getDay() + 6) % 7 // 周一=0 … 周日=6
    const thisMonday = new Date(today)
    thisMonday.setDate(today.getDate() - dow)
    const start = new Date(thisMonday)
    start.setDate(thisMonday.getDate() - 7)
    const end = new Date(thisMonday)
    end.setDate(thisMonday.getDate() - 1)
    return { start: fmtDate(start), end: fmtDate(end) }
  }
  const start = new Date(today.getFullYear(), today.getMonth() - 1, 1)
  const end = new Date(today.getFullYear(), today.getMonth(), 0)
  return { start: fmtDate(start), end: fmtDate(end) }
}

function applyDefaultPeriod() {
  const p = defaultPeriod(periodType.value)
  periodStart.value = p.start
  periodEnd.value = p.end
}

// ---------------------------------------------------------------------------
// 槽位预检（匹配状态实时标注，零查询零模型）
// ---------------------------------------------------------------------------
async function onDatasetChange() {
  report.value = null
  slots.value = []
  selectedSlotIds.value = []
  dateFields.value = []
  timeFieldId.value = ''
  if (!datasetId.value) return
  prechecking.value = true
  try {
    const res = await precheckSlots(datasetId.value)
    dateFields.value = res.date_fields
    if (res.date_fields.length === 1) {
      timeFieldId.value = res.date_fields[0].id
    }
    slots.value = res.slots
    selectedSlotIds.value = res.slots.filter((s) => s.matched).map((s) => s.slot_id)
    if (!selectedSlotIds.value.length) {
      ElMessage.warning('该数据集无可识别的指标槽位，无法生成报告')
    }
  } catch (err: unknown) {
    if (err instanceof DataPilotApiError) {
      ElMessage.error(err.message)
    } else {
      ElMessage.error('槽位预检失败')
    }
  } finally {
    prechecking.value = false
  }
  loadHistory()
}

// ---------------------------------------------------------------------------
// 生成报告（同步 API；失败不落半成品展示）
// ---------------------------------------------------------------------------
async function generate() {
  if (!datasetId.value) {
    ElMessage.warning('请先选择数据集')
    return
  }
  if (dateFields.value.length > 1 && !timeFieldId.value) {
    ElMessage.warning('该数据集有多个日期字段，请选择时间字段')
    return
  }
  if (!selectedSlotIds.value.length) {
    ElMessage.warning('请至少勾选一个已匹配的指标槽位')
    return
  }
  generating.value = true
  try {
    const detail = await createReport({
      dataset_id: datasetId.value,
      period_type: periodType.value,
      period_start: periodStart.value || undefined,
      period_end: periodEnd.value || undefined,
      time_field_id: timeFieldId.value || undefined,
      slot_ids: selectedSlotIds.value,
    })
    report.value = detail
    await loadChartPreviews(detail)
    ElMessage.success('报告生成完成')
    loadHistory()
  } catch (err: unknown) {
    if (err instanceof DataPilotApiError) {
      ElMessage.error(err.message)
    } else {
      ElMessage.error('报告生成失败')
    }
  } finally {
    generating.value = false
  }
}

async function loadChartPreviews(detail: ReportDetail) {
  // 清理旧 blob
  Object.values(chartPreviews.value).forEach((url) => URL.revokeObjectURL(url))
  chartPreviews.value = {}
  for (const a of detail.artifacts) {
    if (a.kind !== 'chart_png') continue
    try {
      const resp = await fetch(artifactDownloadUrl(detail.report_id, a.id))
      if (!resp.ok) continue
      chartPreviews.value[a.id] = URL.createObjectURL(await resp.blob())
    } catch {
      // 预览失败不影响报告展示（下载仍可用）
    }
  }
}

// ---------------------------------------------------------------------------
// 历史列表
// ---------------------------------------------------------------------------
async function loadHistory() {
  loadingHistory.value = true
  try {
    const res = await listReports(datasetId.value || undefined)
    history.value = res.items
    historyTotal.value = res.total
  } catch {
    // 历史加载失败不阻塞主流程
  } finally {
    loadingHistory.value = false
  }
}

async function viewReport(item: ReportListItem) {
  try {
    const detail = await getReport(item.report_id)
    report.value = detail
    await loadChartPreviews(detail)
  } catch (err: unknown) {
    if (err instanceof DataPilotApiError) {
      ElMessage.error(err.message)
    } else {
      ElMessage.error('报告加载失败')
    }
  }
}

// ---------------------------------------------------------------------------
// 展示格式
// ---------------------------------------------------------------------------
const STATUS_LABELS: Record<string, string> = {
  GENERATING: '生成中',
  SUCCEEDED: '成功',
  EMPTY: '空报告',
  FAILED: '失败',
}

const DEGRADE_LABELS: Record<string, string> = {
  no_model: '未配置模型（模板文本兜底）',
  model_timeout: '模型超时（模板文本兜底）',
  model_unavailable: '模型连接或服务暂不可用（模板文本兜底）',
  model_rate_limited: '模型限流（模板文本兜底）',
  model_config_error: '模型鉴权或配置异常（模板文本兜底）',
  model_error: '模型输出不合规（模板文本兜底）',
  validation_failed: '解读校验未通过（模板文本兜底）',
  partial_validation_failed: '该段数字溯源未通过（模板文本兜底）',
  query_failed: '查询失败',
}

function fmtValue(v: number | null, scale?: number): string {
  if (v == null) return '—'
  // 只有 scale=100 的比值（转化率/退货率）是百分比；客单价 scale=1 不带 %（BR-114）
  const suffix = scale === 100 ? '%' : ''
  return `${v.toFixed(2)}${suffix}`
}

function fmtChange(c: number | null): string {
  if (c == null) return '环比 —'
  return `环比 ${c >= 0 ? '+' : ''}${c.toFixed(1)}%`
}

function fmtTime(iso: string | null): string {
  return formatBeijingDateTime(iso)
}

const chartArtifacts = computed(() =>
  (report.value?.artifacts ?? []).filter((a) => a.kind === 'chart_png'),
)
const markdownArtifact = computed(() =>
  (report.value?.artifacts ?? []).find((a) => a.kind === 'markdown'),
)
const csvArtifact = computed(() =>
  (report.value?.artifacts ?? []).find((a) => a.kind === 'csv'),
)

onMounted(async () => {
  try {
    datasets.value = await listDatasets()
  } catch {
    ElMessage.error('数据集列表加载失败')
  }
  applyDefaultPeriod()
  loadHistory()
})
</script>

<template>
  <div class="report-view">
    <!-- ============ 区块一：生成表单 ============ -->
    <section class="panel">
      <div class="panel-head">
        <h2>周报 / 月报</h2>
        <span class="scope-tag">固定指标模板 · 确定性查询 · 解读双校验降级</span>
      </div>

      <div class="form-grid">
        <div class="form-item">
          <label>数据集</label>
          <el-select
            v-model="datasetId"
            placeholder="选择已就绪的数据集"
            :loading="prechecking"
            @change="onDatasetChange"
          >
            <el-option
              v-for="d in readyDatasets"
              :key="d.dataset_id"
              :label="d.name"
              :value="d.dataset_id"
            />
          </el-select>
        </div>

        <div class="form-item">
          <label>周期类型</label>
          <el-radio-group v-model="periodType" @change="applyDefaultPeriod">
            <el-radio-button value="week">自然周</el-radio-button>
            <el-radio-button value="month">自然月</el-radio-button>
          </el-radio-group>
        </div>

        <div class="form-item">
          <label>开始日期</label>
          <el-date-picker
            v-model="periodStart"
            type="date"
            value-format="YYYY-MM-DD"
            :clearable="false"
          />
        </div>

        <div class="form-item">
          <label>结束日期</label>
          <el-date-picker
            v-model="periodEnd"
            type="date"
            value-format="YYYY-MM-DD"
            :clearable="false"
          />
        </div>

        <div class="form-item" v-if="dateFields.length !== 1">
          <label>时间字段</label>
          <el-select v-model="timeFieldId" placeholder="该数据集有多个日期字段，请选择">
            <el-option v-for="f in dateFields" :key="f.id" :label="f.name" :value="f.id" />
          </el-select>
          <div class="field-hint" v-if="datasetId && dateFields.length === 0">
            该数据集无日期字段，无法按周期生成报告
          </div>
          <div class="field-hint" v-else-if="dateFields.length > 1">
            多个日期字段并存，程序不猜测，请指定时间字段
          </div>
        </div>
      </div>

      <!-- 槽位勾选 + 匹配状态实时标注 -->
      <div class="slots-block" v-if="slots.length">
        <label>指标槽位（确定性匹配，未匹配槽位不可勾选）</label>
        <div class="slot-grid">
          <div
            v-for="s in slots"
            :key="s.slot_id"
            class="slot-item"
            :class="{ unmatched: !s.matched }"
          >
            <el-checkbox
              v-model="selectedSlotIds"
              :value="s.slot_id"
              :disabled="!s.matched"
            >
              {{ s.slot_id }} {{ s.name }}
            </el-checkbox>
            <el-tag v-if="s.matched" type="success" size="small">已匹配</el-tag>
            <el-tag v-else type="info" size="small" :title="`缺少角色：${s.missing_roles.join('、')}`">
              缺 {{ s.missing_roles.join('、') }}
            </el-tag>
            <div class="slot-mapping" v-if="s.matched">
              <span v-for="m in s.field_mapping" :key="m.role_id">
                {{ m.field_name }}
              </span>
            </div>
          </div>
        </div>
      </div>

      <div class="form-actions">
        <el-button
          type="primary"
          :loading="generating"
          :disabled="!datasetId"
          @click="generate"
        >
          生成报告
        </el-button>
        <span class="muted small">
          默认取{{ periodType === 'week' ? '上一自然周（周一起）' : '上一自然月' }}，含环比对比
        </span>
      </div>
    </section>

    <!-- ============ 区块二：报告结果 ============ -->
    <section class="panel" v-if="report">
      <div class="panel-head">
        <h3>报告结果</h3>
        <el-tag :type="report.status === 'SUCCEEDED' ? 'success' : report.status === 'FAILED' ? 'danger' : 'warning'">
          {{ STATUS_LABELS[report.status] ?? report.status }}
        </el-tag>
        <span class="muted small">
          {{ report.period_start }} ~ {{ report.period_end }}（{{ report.period_type === 'week' ? '周报' : '月报' }}）
          <template v-if="report.duration_ms != null"> · 耗时 {{ (report.duration_ms / 1000).toFixed(2) }}s</template>
        </span>
      </div>

      <!-- 指标卡 -->
      <div class="metric-cards">
        <div v-for="s in report.slots" :key="s.slot_id" class="metric-card">
          <div class="metric-name">{{ s.name }}</div>
          <template v-if="s.status === 'ok'">
            <div class="metric-value">{{ fmtValue(s.current, s.scale) }}</div>
            <div class="metric-sub">
              上期 {{ fmtValue(s.previous, s.scale) }} · {{ fmtChange(s.change) }}
            </div>
          </template>
          <template v-else>
            <div class="metric-value na">查询失败</div>
            <div class="metric-sub">{{ s.error_type ?? '未知错误' }}</div>
          </template>
          <div class="metric-formula">{{ s.formula }}</div>
        </div>
      </div>

      <!-- 图表 -->
      <div class="charts-block" v-if="chartArtifacts.length">
        <h4>图表</h4>
        <div class="chart-grid">
          <figure v-for="a in chartArtifacts" :key="a.id">
            <img v-if="chartPreviews[a.id]" :src="chartPreviews[a.id]" :alt="a.relative_path" />
            <figcaption>
              <a :href="artifactDownloadUrl(report.report_id, a.id)">下载 PNG</a>
            </figcaption>
          </figure>
        </div>
      </div>

      <!-- 解读（模型 / 模板降级明确标注） -->
      <div class="sections-block">
        <h4>解读</h4>
        <div v-for="sec in report.sections" :key="sec.slot_id" class="section-item">
          <div class="section-head">
            <strong>{{ sec.slot_id }}</strong>
            <el-tag :type="sec.source === 'model' ? 'primary' : 'info'" size="small">
              {{ sec.source === 'model' ? '模型解读' : '模板文本' }}
            </el-tag>
            <span v-if="sec.degrade_reason" class="muted small">
              {{ DEGRADE_LABELS[sec.degrade_reason] ?? sec.degrade_reason }}
            </span>
          </div>
          <p>{{ sec.text }}</p>
        </div>
      </div>

      <!-- 口径与证据 -->
      <details class="caliber">
        <summary>口径说明与执行证据</summary>
        <div v-for="s in report.slots" :key="s.slot_id" class="evidence-item">
          <strong>{{ s.name }}</strong>（{{ s.formula }}）
          <ul>
            <li v-for="(q, i) in s.queries" :key="i">
              <code>{{ q.sql }}</code>
              <span class="muted small">
                [{{ q.period }}/{{ q.part }}] params={{ JSON.stringify(q.params) }} · result_hash={{ q.result_hash.slice(0, 12) }}…
              </span>
            </li>
          </ul>
        </div>
        <p class="muted small">
          环比 =（本期 − 上期）÷ 上期 × 100%，上期为 0 或缺失时显示「—」；
          数值展示保留 2 位小数（ROUND_HALF_UP）。
        </p>
      </details>

      <!-- 降级与告警 -->
      <div class="warnings" v-if="report.warnings.length">
        <h4>提示</h4>
        <ul>
          <li v-for="(w, i) in report.warnings" :key="i">{{ w }}</li>
        </ul>
      </div>
      <div class="warnings" v-if="report.error_code">
        <h4>错误</h4>
        <p>{{ report.error_code }}：{{ report.error_detail }}</p>
      </div>

      <!-- 三件套下载 + 生成信息 -->
      <div class="downloads">
        <h4>下载</h4>
        <a
          v-if="markdownArtifact"
          class="dl-btn"
          :href="artifactDownloadUrl(report.report_id, markdownArtifact.id)"
        >Markdown 报告</a>
        <a
          v-if="csvArtifact"
          class="dl-btn"
          :href="artifactDownloadUrl(report.report_id, csvArtifact.id)"
        >CSV 指标明细</a>
        <a
          v-for="a in chartArtifacts"
          :key="a.id"
          class="dl-btn"
          :href="artifactDownloadUrl(report.report_id, a.id)"
        >PNG 图表</a>
      </div>

      <div class="gen-info muted small">
        report_hash={{ report.report_hash }}
        <template v-if="report.prompt_id">
          · prompt={{ report.prompt_id }}@{{ report.prompt_version }}（{{ (report.prompt_hash ?? '').slice(0, 12) }}…）
        </template>
        <template v-else>· 解读未使用模型</template>
      </div>
    </section>

    <!-- ============ 区块三：历史列表 ============ -->
    <section class="panel">
      <div class="panel-head">
        <h3>历史报告</h3>
        <el-button size="small" @click="loadHistory">刷新</el-button>
        <span class="muted small">共 {{ historyTotal }} 份</span>
      </div>
      <el-table :data="history" v-loading="loadingHistory" @row-click="viewReport" class="history-table">
        <el-table-column prop="period_start" label="周期起" width="110" />
        <el-table-column prop="period_end" label="周期止" width="110" />
        <el-table-column label="类型" width="80">
          <template #default="{ row }">{{ row.period_type === 'week' ? '周报' : '月报' }}</template>
        </el-table-column>
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tag
              size="small"
              :type="row.status === 'SUCCEEDED' ? 'success' : row.status === 'FAILED' ? 'danger' : 'warning'"
            >{{ STATUS_LABELS[row.status] ?? row.status }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="生成时间" width="170">
          <template #default="{ row }">{{ fmtTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="操作">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click.stop="viewReport(row)">查看</el-button>
          </template>
        </el-table-column>
        <template #empty>
          <span class="muted">暂无历史报告，生成一次后可在此查看</span>
        </template>
      </el-table>
    </section>
  </div>
</template>

<style scoped>
.report-view { display: flex; flex-direction: column; gap: 20px; }
.panel {
  background: #fff;
  border: 1px solid #ebeef5;
  border-radius: 8px;
  padding: 20px;
}
.panel-head { display: flex; align-items: center; gap: 12px; margin-bottom: 16px; }
.panel-head h2, .panel-head h3 { margin: 0; }
.scope-tag {
  font-size: 12px; color: #909399; background: #f4f4f5;
  padding: 2px 8px; border-radius: 10px;
}
.muted { color: #909399; }
.small { font-size: 12px; }

.form-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 16px;
}
.form-item { display: flex; flex-direction: column; gap: 6px; }
.form-item label { font-size: 13px; color: #606266; }
.field-hint { font-size: 12px; color: #e6a23c; }

.slots-block { margin-top: 16px; }
.slots-block > label { font-size: 13px; color: #606266; }
.slot-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
  gap: 10px;
  margin-top: 8px;
}
.slot-item {
  border: 1px solid #ebeef5;
  border-radius: 6px;
  padding: 8px 12px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.slot-item.unmatched { background: #fafafa; opacity: 0.75; }
.slot-mapping { width: 100%; font-size: 12px; color: #909399; }
.slot-mapping span {
  background: #f0f2f5; border-radius: 4px; padding: 1px 6px; margin-right: 6px;
}

.form-actions { margin-top: 16px; display: flex; align-items: center; gap: 12px; }

.metric-cards {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: 12px;
}
.metric-card {
  border: 1px solid #ebeef5;
  border-radius: 6px;
  padding: 12px;
}
.metric-name { font-size: 13px; color: #606266; }
.metric-value { font-size: 22px; font-weight: 600; color: #1f2d3d; margin: 4px 0; }
.metric-value.na { color: #f56c6c; font-size: 16px; }
.metric-sub { font-size: 12px; color: #909399; }
.metric-formula { font-size: 11px; color: #c0c4cc; margin-top: 6px; word-break: break-all; }

.charts-block, .sections-block, .warnings, .downloads { margin-top: 16px; }
.charts-block h4, .sections-block h4, .warnings h4, .downloads h4 { margin: 0 0 8px; }
.chart-grid { display: flex; flex-wrap: wrap; gap: 16px; }
.chart-grid figure { margin: 0; }
.chart-grid img { max-width: 420px; border: 1px solid #ebeef5; border-radius: 6px; }
.chart-grid figcaption { font-size: 12px; margin-top: 4px; }

.section-item {
  border-left: 3px solid #409eff;
  padding: 4px 12px;
  margin-bottom: 10px;
  background: #f7f9fc;
  border-radius: 0 6px 6px 0;
}
.section-head { display: flex; align-items: center; gap: 8px; margin-bottom: 4px; }
.section-item p { margin: 4px 0; font-size: 13px; line-height: 1.7; }

.caliber {
  margin-top: 16px;
  background: #f4f4f5;
  border-radius: 6px;
  padding: 10px 14px;
  font-size: 13px;
}
.caliber summary { cursor: pointer; color: #606266; font-weight: 600; }
.evidence-item { margin: 10px 0; }
.evidence-item ul { margin: 6px 0 0; padding-left: 18px; }
.evidence-item code {
  display: block;
  background: #fff;
  border: 1px solid #ebeef5;
  border-radius: 4px;
  padding: 4px 8px;
  font-size: 11px;
  word-break: break-all;
  white-space: pre-wrap;
}

.warnings ul { margin: 0; padding-left: 18px; color: #e6a23c; font-size: 13px; }
.warnings p { color: #f56c6c; font-size: 13px; margin: 0; }

.dl-btn {
  display: inline-block;
  margin-right: 12px;
  padding: 6px 14px;
  background: #409eff;
  color: #fff;
  border-radius: 6px;
  text-decoration: none;
  font-size: 13px;
}
.dl-btn:hover { background: #66b1ff; }

.gen-info {
  margin-top: 14px;
  border-top: 1px dashed #ebeef5;
  padding-top: 10px;
  word-break: break-all;
}

.history-table { cursor: pointer; }
</style>
