<script setup lang="ts">
import { ref, computed } from 'vue'
import type { EvidenceView, RunState } from '../api/runs'
import { getMatchedRowCountLabel, getRowCountSummary } from '../utils/rowCount'
import { formatAnalysisDuration, getLocalDateTimePresentation } from '../utils/dateTime'

const props = defineProps<{
  visible: boolean
  evidence: EvidenceView | null
  runId: string | null
  state: RunState | null
  elapsedMs: number | null
  rowCount: number | null
  totalRowCount: number | null
  truncated: boolean | null
}>()
const emit = defineEmits<{ (e: 'update:visible', v: boolean): void }>()

const sqlExpanded = ref(false)

const startedAt = computed(() => getLocalDateTimePresentation(props.evidence?.executed_at))
const elapsedText = computed(() =>
  formatAnalysisDuration(props.elapsedMs ?? props.evidence?.duration_ms)
)

const countSummary = computed(() => getRowCountSummary({
  row_count: props.evidence?.row_count ?? props.rowCount,
  total_row_count: props.evidence?.total_row_count ?? props.totalRowCount,
  truncated: props.evidence?.truncated ?? props.truncated,
  ...props.evidence,
}))
const matchedLabel = computed(() => props.evidence ? getMatchedRowCountLabel(props.evidence) : null)

function close() { emit('update:visible', false) }
</script>

<template>
  <el-drawer
    :model-value="visible"
    @update:model-value="emit('update:visible', $event)"
    title="结果证据"
    direction="rtl"
    size="min(520px, 100%)"
  >
    <div class="evidence" v-if="evidence">
      <section class="section">
        <h4>来源</h4>
        <p>数据集: <strong>{{ evidence.dataset_name ?? evidence.dataset_id }}</strong></p>
        <p v-if="evidence.source_file">
          源文件: {{ evidence.source_file.original_name }}
          <span class="muted-small"> · {{ evidence.source_file.row_count }}行 × {{ evidence.source_file.column_count }}列</span>
        </p>
        <p v-if="evidence.data_version != null">数据版本: {{ evidence.data_version }}</p>
      </section>

      <section class="section" v-if="evidence.metric_snapshot || evidence.time_range || evidence.filters?.length">
        <h4>查询条件</h4>
        <p v-if="evidence.measurement">指标: {{ JSON.stringify(evidence.measurement) }}</p>
        <p v-if="evidence.time_range">时间范围: {{ JSON.stringify(evidence.time_range) }}</p>
        <p v-if="evidence.dimensions?.length">维度: {{ evidence.dimensions.map(d => JSON.stringify(d)).join(', ') }}</p>
        <div v-if="evidence.filters?.length" class="filter-block">
          过滤条件:
          <ul class="cond-list">
            <li v-for="(f, i) in evidence.filters" :key="i">{{ JSON.stringify(f) }}</li>
          </ul>
        </div>
      </section>

      <section class="section">
        <h4>执行信息</h4>
        <p>运行 ID: <code>{{ runId ?? '-' }}</code></p>
        <p>
          开始时间: {{ startedAt.text }}
          <template v-if="startedAt.status === 'beijing'">（北京时间）</template>
        </p>
        <p>分析总耗时（含模型理解与查询执行）: {{ elapsedText }}</p>
        <p>行数口径: {{ countSummary.primary }}</p>
        <p v-if="countSummary.detail">{{ countSummary.detail }}</p>
        <p v-if="matchedLabel">{{ matchedLabel }}</p>
        <p>实际返回行数: {{ evidence.row_count ?? rowCount ?? '-' }}</p>
      </section>

      <section class="section" v-if="evidence.prompt_id || evidence.metric_versions?.length">
        <h4>模型输入口径</h4>
        <p v-if="evidence.metric_versions?.length">
          指标版本:
          <span v-for="(mv, i) in evidence.metric_versions" :key="mv.metric_id">
            {{ i > 0 ? '、' : '' }}{{ mv.name }} {{ mv.revision != null ? 'v' + mv.revision : '（无版本记录）' }}
          </span>
        </p>
        <p v-if="evidence.prompt_id">prompt_id: {{ evidence.prompt_id }}</p>
        <p>prompt_version: {{ evidence.prompt_version ?? '-' }}</p>
        <p>prompt_hash: <code>{{ evidence.prompt_hash ?? '-' }}</code></p>
      </section>

      <section class="section">
        <button
          type="button"
          class="sql-header"
          aria-controls="evidence-sql-content"
          :aria-expanded="sqlExpanded"
          @click="sqlExpanded = !sqlExpanded"
        >
          <span class="clickable">{{ sqlExpanded ? '收起实际 SQL' : '查看实际 SQL（默认折叠）' }}</span>
          <el-icon><arrow-down v-if="!sqlExpanded" /><arrow-up v-else /></el-icon>
        </button>
        <pre
          v-if="sqlExpanded"
          id="evidence-sql-content"
          class="sql"
        >{{ evidence.executed_sql ?? '(未执行查询)' }}</pre>
      </section>
    </div>

    <div v-else class="empty">
      <el-empty description="暂无可展示的证据。"></el-empty>
    </div>

    <template #footer>
      <el-button @click="close">关闭</el-button>
    </template>
  </el-drawer>
</template>

<style scoped>
.evidence .section { margin-bottom: 16px; padding-bottom: 12px; border-bottom: 1px solid #ebeef5; }
.evidence h4 { margin: 0 0 6px; font-size: 14px; color: #1f2d3d; }
.evidence p { margin: 2px 0; font-size: 13px; color: #606266; }
.cond-list { margin: 2px 0; padding-left: 18px; }
.muted-small { font-size: 12px; color: #909399; }

.sql-header {
  display: flex; justify-content: space-between; align-items: center;
  width: 100%;
  padding: 0;
  border: 0;
  background: transparent;
  font-family: inherit;
  text-align: left;
  cursor: pointer; user-select: none; color: #409eff;
}
.sql-header:focus-visible {
  outline: 2px solid var(--el-color-primary);
  outline-offset: 4px;
  border-radius: 2px;
}
.clickable { font-size: 13px; }
.sql {
  background: #f5f7fa; padding: 8px 10px; border-radius: 4px;
  font-family: monospace; font-size: 12px; white-space: pre-wrap;
  color: #303133; max-height: 280px; overflow: auto;
  margin-top: 6px;
}
code { font-family: monospace; font-size: 12px; color: #606266; }
.empty { text-align: center; padding: 40px; }
</style>
