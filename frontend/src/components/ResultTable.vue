<script setup lang="ts">
import { computed } from 'vue'
import { ElMessage } from 'element-plus'
import type { ResultView } from '../api/runs'
import { rowToText, copyText, type CopyStatus } from '../utils/copyText'
import { getRowCountSummary } from '../utils/rowCount'
import { getTrendPresentation } from '../utils/trend'

const props = defineProps<{ result: ResultView }>()
// DP-068 / FR-045：复制失败（EX-051/EX-052）时交给父组件走降级弹窗（BR-058）
const emit = defineEmits<{
  (e: 'copy-fallback', payload: { text: string; status: CopyStatus }): void
}>()

async function handleRowCopy(rowIndex: number) {
  const text = rowToText(props.result, rowIndex)
  const status = await copyText(text)
  if (status === 'ok') {
    ElMessage.success('已复制该行（含表头）')
    return
  }
  emit('copy-fallback', { text, status })
}

const displayCols = computed(() => props.result.columns ?? [])
const displayRows = computed(() => props.result.rows ?? [])

const countSummary = computed(() => getRowCountSummary(props.result))
const hasTruncationHint = computed(() => Boolean(countSummary.value.detail))
const trend = computed(() => getTrendPresentation(props.result.columns))

function columnLabel(col: { name: string }, index: number): string {
  if (trend.value?.columnName === col.name) {
    return `${index + 1}. ${trend.value.title}`
  }
  return `${index + 1}. ${col.name}`
}

// 后端 rows 是数组格式（不是对象），需要用 index 渲染
function cellValue(row: unknown, colIndex: number): unknown {
  if (Array.isArray(row)) return row[colIndex]
  if (row && typeof row === 'object') {
    const r = row as Record<string, unknown>
    // 兼容对象格式（如果后端未来改了）
    const byIndex = Object.values(r)[colIndex]
    return byIndex ?? r[String(colIndex)]
  }
  return null
}
</script>

<template>
  <div class="result-table-wrap">
    <el-alert
      v-if="hasTruncationHint"
      type="warning"
      show-icon
      :closable="false"
      :title="`${countSummary.primary}。${countSummary.detail}`"
      style="margin-bottom: 8px"
    />

    <el-alert
      v-if="trend && !props.result.empty"
      type="info"
      show-icon
      :closable="false"
      :title="trend.noZeroFill"
      style="margin-bottom: 8px"
    />

    <el-alert
      v-if="props.result.empty"
      type="info"
      show-icon
      :closable="false"
      title="无符合条件的数据"
      description="未生成图表和分析结论。你可以修改时间范围或过滤条件。"
      style="margin-bottom: 8px"
    />

    <div class="table-scroll">
      <el-table
        :data="displayRows"
        border
        stripe
        max-height="480"
        style="width: max-content; min-width: 100%"
        empty-text="无数据"
        :show-summary="false"
      >
        <el-table-column
          v-for="(col, colIndex) in displayCols"
          :key="colIndex"
          :label="columnLabel(col, colIndex)"
          min-width="160"
          show-overflow-tooltip
        >
          <template #default="{ row }">
            {{ cellValue(row, colIndex) }}
          </template>
        </el-table-column>

        <!-- FR-045 单行复制（Q2=A）：行尾悬浮按钮 -->
        <el-table-column width="64" align="center" fixed="right">
          <template #default="{ $index }">
            <el-button
              link
              type="primary"
              size="small"
              class="row-copy-btn"
              :aria-label="`复制第 ${$index + 1} 行结果（含表头）`"
              :title="`复制第 ${$index + 1} 行（含表头）`"
              @click="handleRowCopy($index)"
            >复制</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <div class="footer-muted">
      {{ countSummary.primary }} · 实际展示 {{ props.result.row_count }} 行 · 结果哈希（用于核对表格、图表与导出是否同源）:
      <code class="hash">{{ props.result.result_hash?.slice(0, 16) ?? '-' }}...</code>
    </div>
  </div>
</template>

<style scoped>
.table-scroll {
  overflow-x: auto;
  overflow-y: hidden;
}
.footer-muted {
  margin-top: 8px;
  font-size: 12px;
  color: #909399;
  text-align: right;
}
.hash { font-family: monospace; color: #606266; }
/* FR-045：行级复制按钮平时隐藏，悬停行或键盘聚焦时出现 */
.row-copy-btn { opacity: 0; transition: opacity 0.15s; }
.result-table-wrap :deep(.el-table__row:hover) .row-copy-btn,
.row-copy-btn:focus-visible { opacity: 1; }
.row-copy-btn:focus-visible {
  outline: 2px solid var(--el-color-primary);
  outline-offset: 2px;
  border-radius: 3px;
}
/* 触屏没有稳定的悬停状态，行复制入口保持可见 */
@media (hover: none) {
  .row-copy-btn { opacity: 1; }
}
</style>
