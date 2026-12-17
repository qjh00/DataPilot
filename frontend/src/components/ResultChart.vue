<script setup lang="ts">
import { ref, watch, onMounted, onUnmounted, computed } from 'vue'
import {
  fetchRunChart,
  getRun,
  switchRunChart,
  type ChartType,
  type RunEvent,
  type RunChartInfo,
} from '../api/runs'

const props = defineProps<{
  runId: string | null
  chartSettled?: boolean
  events?: RunEvent[]
}>()
const emit = defineEmits<{
  (e: 'chart-change', info: RunChartInfo | null): void
}>()

const info = ref<RunChartInfo | null>(null)
watch(info, value => emit('chart-change', value), { deep: true })
const loading = ref(false)
const switching = ref(false)
const switchError = ref('')
const imgTs = ref(Date.now())
const pending = ref(false)
const waitTimedOut = ref(false)
let pollTimer: number | null = null
let startedAt = 0
const CHART_WAIT_MS = 20_000
const CHART_POLL_MS = 1_000

// FR-041 不出图口径文案（与后端 reason 对应）
const REASON_LABELS: Record<string, string> = {
  single_row: '结果为单行汇总或数据点不足，未生成图表。你可以修改时间范围或过滤条件。',
  empty: '无符合条件的数据，未生成图表。',
  no_numeric: '结果没有数值字段，未生成图表。',
  no_x: '结果没有可用的分类或时间字段，未生成图表。',
  no_result: '结果尚未生成，暂无图表。',
  skipped: '未生成图表。',
}

const TYPE_LABELS: Record<ChartType, string> = { bar: '柱状图', line: '折线图' }

// FR-042 验收 2：不适合的类型要"提示限制"，不能只置灰不给原因
const blockHints = computed(() => {
  const hints: string[] = []
  const rs = info.value?.reasons
  const sw = info.value?.switchable
  if (!rs || !sw) return hints
  for (const t of ['bar', 'line'] as ChartType[]) {
    if (!sw[t] && rs[t]) hints.push(`${TYPE_LABELS[t]}不可用：${rs[t]}`)
  }
  return hints
})

function stopPolling() {
  if (pollTimer !== null) {
    window.clearTimeout(pollTimer)
    pollTimer = null
  }
}

function schedulePoll() {
  stopPolling()
  if (!props.runId || props.chartSettled || waitTimedOut.value) {
    pending.value = false
    return
  }
  if (Date.now() - startedAt >= CHART_WAIT_MS) {
    pending.value = false
    waitTimedOut.value = true
    return
  }
  pending.value = true
  pollTimer = window.setTimeout(() => void load({ preserveLoading: true }), CHART_POLL_MS)
}

async function load(options: { preserveLoading?: boolean } = {}) {
  if (!props.runId) return
  const runId = props.runId
  stopPolling()
  if (!options.preserveLoading) {
    startedAt = Date.now()
    waitTimedOut.value = false
  }
  loading.value = !options.preserveLoading
  switchError.value = ''
  try {
    const [next, runState] = await Promise.all([
      fetchRunChart(runId),
      getRun(runId),
    ])
    if (runId !== props.runId) return
    info.value = next
    imgTs.value = Date.now()
    const chartDone = (runState.events ?? []).some((event) =>
      ['chart.generated', 'chart.skipped', 'CHART_RENDER_FAILED'].includes(
        event.event_type
      )
    )
    // 后端图表产物存在，或事件已明确 skipped/failed，都停止等待。
    if (next.available || chartDone || props.chartSettled) {
      pending.value = false
      stopPolling()
    } else {
      schedulePoll()
    }
  } catch {
    if (runId !== props.runId) return
    info.value = null
    schedulePoll()
  } finally {
    if (runId === props.runId) loading.value = false
  }
}

function retry() {
  void load()
}

watch(
  () => props.events?.map((event) => event.event_type).join(',') ?? '',
  (eventTypes) => {
    if (!pending.value || !eventTypes) return
    if (/(^|,)(chart\.generated|chart\.skipped|CHART_RENDER_FAILED)(,|$)/.test(eventTypes)) {
      void load({ preserveLoading: true })
    }
  }
)

async function onSwitch(type: ChartType) {
  if (!props.runId || !info.value || switching.value || info.value.chart_type === type)
    return
  if (info.value.switchable && !info.value.switchable[type]) return
  switching.value = true
  switchError.value = ''
  try {
    info.value = await switchRunChart(props.runId, type)
    imgTs.value = Date.now()
  } catch (e: unknown) {
    const err = e as { response?: { data?: { error?: { message?: string } } } }
    switchError.value =
      err?.response?.data?.error?.message ?? '切换失败，已保留原图表'
  } finally {
    switching.value = false
  }
}

onMounted(() => void load())
watch(
  () => props.runId,
  () => {
    stopPolling()
    info.value = null
    pending.value = false
    waitTimedOut.value = false
    void load()
  }
)
onUnmounted(stopPolling)
</script>

<template>
  <div class="result-chart-wrap">
    <div v-if="loading" class="muted-small">正在加载图表…</div>

    <el-alert
      v-else-if="pending"
      type="info"
      show-icon
      :closable="false"
      title="表格已生成，图表正在准备中"
      description="图表会在后台完成后自动显示，你可以先查看表格或继续提问。"
    />

    <el-alert
      v-else-if="waitTimedOut"
      type="warning"
      show-icon
      :closable="false"
      title="图表准备时间较长"
      description="查询结果和证据不受影响。你可以稍后重试加载图表。"
    >
      <el-button size="small" style="margin-top: 8px" @click="retry">重新加载图表</el-button>
    </el-alert>

    <el-alert
      v-else-if="info && !info.available"
      type="info"
      show-icon
      :closable="false"
      title="未生成图表"
      :description="REASON_LABELS[info.reason ?? ''] ?? '未生成图表。'"
    />

    <template v-else-if="info && info.available">
      <div class="chart-switch">
        <span class="muted-small">图表类型：</span>
        <el-radio-group
          :model-value="info.chart_type"
          size="small"
          :disabled="switching"
          @change="(v: string | number | boolean | undefined) => onSwitch(v as ChartType)"
        >
          <el-radio-button
            v-for="t in ['bar', 'line'] as ChartType[]"
            :key="t"
            :value="t"
            :disabled="!info.switchable?.[t]"
            :title="info.switchable?.[t] ? '' : (info.reasons?.[t] ?? '')"
          >
            {{ TYPE_LABELS[t] }}
            <span v-if="info.default_type === t" class="default-tag">默认</span>
          </el-radio-button>
        </el-radio-group>
        <span v-if="switching" class="muted-small">正在重新绘制…</span>
      </div>

      <el-alert
        v-for="h in blockHints"
        :key="h"
        type="info"
        show-icon
        :closable="false"
        :title="h"
        style="margin: 8px 0"
      />

      <el-alert
        v-if="switchError"
        type="warning"
        show-icon
        :closable="false"
        :title="switchError"
        style="margin: 8px 0"
      />

      <img
        v-if="info.artifact_id"
        class="chart-img"
        :src="`/api/v1/artifacts/${info.artifact_id}?t=${imgTs}`"
        :alt="info.title ?? '结果图表'"
      />
    </template>

    <div v-else class="muted-small">暂无图表信息。</div>
  </div>
</template>

<style scoped>
.chart-switch {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
  flex-wrap: wrap;
}
.default-tag {
  margin-left: 4px;
  font-size: 11px;
  color: #409eff;
}
.chart-img {
  max-width: 100%;
  border: 1px solid #ebeef5;
  border-radius: 6px;
}
.muted-small {
  font-size: 12px;
  color: #909399;
}
</style>
