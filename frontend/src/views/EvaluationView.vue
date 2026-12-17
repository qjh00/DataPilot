<script setup lang="ts">
/**
 * DP-082：评估看板（FR-065）。
 * 三区块：运行质量统计（运行侧描述性统计）/ 用户反馈 / AI 评估结论（黄金集），
 * 分区展示、口径标注（BR-072），两者不得混称（运行统计不代表模型准确率）。
 * 只读派生展示（BR-067）：不回写、不修改任何数据；AI 链路零改动。
 */
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { FEEDBACK_REASON_LABELS } from '../api/runs'
import { formatBeijingDateTime } from '../utils/dateTime'
import { useAuthStore } from '../stores/auth'
import {
  fetchDashboard,
  type DashboardResponse,
  type EvalSummaryView,
} from '../api/evaluations'

const loading = ref(false)
const data = ref<DashboardResponse | null>(null)
const rangePreset = ref<'all' | '7d' | '30d'>('all')

// 结果分组标签与含状态说明（BR-069）
const GROUP_LABELS: Record<string, string> = {
  succeeded: '成功',
  refused: '拒答',
  pending_clarification: '待澄清',
  failed: '失败',
  in_progress: '进行中',
  other: '其他',
}
const GROUP_HINTS: Record<string, string> = {
  succeeded: '成功（含空结果）：SUCCEEDED / EMPTY',
  refused: '拒答：REFUSED',
  pending_clarification: '待澄清（挂起，可继续对话）：PENDING_CLARIFICATION',
  failed: '失败（含超时）：FAILED / TIMED_OUT',
  in_progress: '进行中：CREATED ~ VERIFYING',
  other: '其他（未知状态兜底）',
}

async function load() {
  loading.value = true
  try {
    let start: string | undefined
    if (rangePreset.value !== 'all') {
      const days = rangePreset.value === '7d' ? 7 : 30
      start = new Date(Date.now() - days * 24 * 3600 * 1000).toISOString()
    }
    data.value = await fetchDashboard(start)
  } catch (err: any) {
    ElMessage.error(err?.message || '加载失败')
  } finally {
    loading.value = false
  }
}

const isEmpty = computed(() => {
  const d = data.value
  if (!d) return false
  return (
    d.run_stats.total === 0 &&
    d.feedback_stats.useful + d.feedback_stats.useless === 0 &&
    !d.eval_summary.latest
  )
})

function pct(v: number | null): string {
  return v == null ? '—' : `${(v * 100).toFixed(1)}%`
}

function fmtMs(v: number | null): string {
  if (v == null) return '—'
  return v < 1000 ? `${v}ms` : `${(v / 1000).toFixed(2)}s`
}

interface BarRow {
  key: string
  label: string
  count: number
  ratio: number // 占最大值比例（0~1），用于条形宽度
  share: number | null // 占总数比例
}

function toBars(
  counts: Record<string, number>,
  labelOf: (key: string) => string,
  total: number,
): BarRow[] {
  const entries = Object.entries(counts).sort((a, b) => b[1] - a[1])
  const max = entries.reduce((m, [, n]) => Math.max(m, n), 0) || 1
  return entries.map(([key, count]) => ({
    key,
    label: labelOf(key),
    count,
    ratio: count / max,
    share: total > 0 ? count / total : null,
  }))
}

const groupBars = computed<BarRow[]>(() => {
  const d = data.value
  if (!d) return []
  const groups = d.run_stats.groups as unknown as Record<string, number>
  return toBars(groups, (k) => GROUP_LABELS[k] ?? k, d.run_stats.total)
})

const errorBars = computed<BarRow[]>(() => {
  const d = data.value
  if (!d) return []
  const total = Object.values(d.run_stats.error_codes).reduce((a, b) => a + b, 0)
  return toBars(d.run_stats.error_codes, (k) => k, total)
})

const reasonBars = computed<BarRow[]>(() => {
  const d = data.value
  if (!d) return []
  const total = Object.values(d.feedback_stats.reasons).reduce((a, b) => a + b, 0)
  return toBars(
    d.feedback_stats.reasons,
    (k) => FEEDBACK_REASON_LABELS[k] ?? k,
    total,
  )
})

function fmtTime(iso: string | null): string {
  return formatBeijingDateTime(iso)
}

const latest = computed<EvalSummaryView | null>(
  () => data.value?.eval_summary.latest ?? null,
)

const auth = useAuthStore()
const isAdmin = computed(() => auth.user?.role === 'admin')

onMounted(() => {
  // 即使绕过路由直接挂载组件，也不请求管理员统计接口。
  if (isAdmin.value) void load()
})
</script>

<template>
  <el-card v-if="!isAdmin" class="denied-card" shadow="never">
    <el-result icon="warning" title="没有权限访问评估看板" sub-title="评估数据仅对管理员开放，如需权限请联系管理员" />
  </el-card>
  <div v-else class="eval-view" v-loading="loading">
    <div class="toolbar">
      <h2>评估看板</h2>
      <el-radio-group v-model="rangePreset" size="default" @change="load">
        <el-radio-button value="all">全部历史</el-radio-button>
        <el-radio-button value="7d">近 7 天</el-radio-button>
        <el-radio-button value="30d">近 30 天</el-radio-button>
      </el-radio-group>
      <el-button @click="load">刷新</el-button>
    </div>

    <!-- EX-060 空态 -->
    <div v-if="isEmpty" class="empty-state">
      <p>暂无执行记录，完成一次分析后可在此查看质量概览</p>
      <p class="muted">AI 评估结论可在跑完黄金集评估后通过登记导入展示</p>
    </div>

    <template v-else-if="data">
      <!-- ============ 区块一：运行质量（运行侧描述性统计） ============ -->
      <section class="panel">
        <div class="panel-head">
          <h3>运行质量统计</h3>
          <span class="scope-tag">运行侧描述性统计，不代表模型准确率</span>
        </div>

        <div class="cards">
          <div class="card">
            <div class="card-value">{{ data.run_stats.total }}</div>
            <div class="card-label">总运行数</div>
          </div>
          <div class="card">
            <div class="card-value">{{ data.run_stats.terminal }}</div>
            <div class="card-label">终态运行数</div>
          </div>
          <div class="card">
            <div class="card-value" :class="{ na: data.run_stats.success_rate == null }">
              {{ pct(data.run_stats.success_rate) }}
            </div>
            <div class="card-label">成功率</div>
            <div v-if="data.run_stats.success_rate == null" class="card-note">暂无数据</div>
          </div>
          <div class="card">
            <div class="card-value">{{ fmtMs(data.run_stats.duration_ms.avg) }}</div>
            <div class="card-label">平均耗时</div>
          </div>
          <div class="card">
            <div class="card-value">{{ fmtMs(data.run_stats.duration_ms.max) }}</div>
            <div class="card-label">最大耗时</div>
          </div>
          <div class="card">
            <div class="card-value">{{ data.run_stats.with_retry }}</div>
            <div class="card-label">含重试运行数</div>
          </div>
          <div class="card">
            <div class="card-value" :class="{ na: data.run_stats.truncated_rate == null }">
              {{ pct(data.run_stats.truncated_rate) }}
            </div>
            <div class="card-label">结果截断率</div>
            <div v-if="data.run_stats.truncated_rate == null" class="card-note">暂无数据</div>
          </div>
        </div>

        <h4>结果分布</h4>
        <div class="bar-row" v-for="row in groupBars" :key="row.key">
          <span class="bar-label" :title="GROUP_HINTS[row.key]">{{ row.label }}</span>
          <div class="bar-track">
            <div class="bar-fill" :style="{ width: `${row.ratio * 100}%` }" />
          </div>
          <span class="bar-count">
            {{ row.count }}<template v-if="row.share != null">（{{ pct(row.share) }}）</template>
          </span>
        </div>
        <p class="muted small">分组含状态说明：鼠标悬停分组名可查看所含状态</p>

        <template v-if="errorBars.length">
          <h4>错误码分布</h4>
          <div class="bar-row" v-for="row in errorBars" :key="row.key">
            <span class="bar-label">{{ row.label }}</span>
            <div class="bar-track">
              <div class="bar-fill warn" :style="{ width: `${row.ratio * 100}%` }" />
            </div>
            <span class="bar-count">
              {{ row.count }}<template v-if="row.share != null">（{{ pct(row.share) }}）</template>
            </span>
          </div>
        </template>

        <template v-if="data.run_stats.prompt_versions.length">
          <h4>Prompt 版本分布</h4>
          <div class="bar-row" v-for="row in data.run_stats.prompt_versions" :key="row.prompt_id + row.version">
            <span class="bar-label">{{ row.prompt_id }}@{{ row.version }}</span>
            <div class="bar-track">
              <div class="bar-fill" :style="{ width: `${(row.count / data.run_stats.total) * 100}%` }" />
            </div>
            <span class="bar-count">{{ row.count }}</span>
          </div>
        </template>

        <details class="caliber">
          <summary>口径说明</summary>
          <ul>
            <li>成功率 = 成功组 ÷ 终态运行数；待澄清与进行中不计入分母；分母为 0 显示「—」。</li>
            <li>成功组 = SUCCEEDED ∪ EMPTY；失败组 = FAILED ∪ TIMED_OUT。</li>
            <li>耗时只统计 duration_ms 非空的运行；结果截断率 = 截断数 ÷ 成功组。</li>
            <li>本区为运行侧描述性统计，模型准确率以「AI 评估结论」区为准。</li>
          </ul>
        </details>
      </section>

      <!-- ============ 区块二：用户反馈 ============ -->
      <section class="panel">
        <div class="panel-head">
          <h3>用户反馈</h3>
          <span class="scope-tag">当前有效评价口径（一次运行至多一条评价）</span>
        </div>

        <div class="cards">
          <div class="card">
            <div class="card-value">{{ data.feedback_stats.useful + data.feedback_stats.useless }}</div>
            <div class="card-label">评价总条数</div>
          </div>
          <div class="card">
            <div class="card-value" :class="{ na: data.feedback_stats.useful_rate == null }">
              {{ pct(data.feedback_stats.useful_rate) }}
            </div>
            <div class="card-label">有用率</div>
            <div v-if="data.feedback_stats.useful_rate == null" class="card-note">暂无数据</div>
          </div>
          <div class="card">
            <div class="card-value" :class="{ na: data.feedback_stats.coverage_rate == null }">
              {{ pct(data.feedback_stats.coverage_rate) }}
            </div>
            <div class="card-label">反馈覆盖率</div>
            <div v-if="data.feedback_stats.coverage_rate == null" class="card-note">暂无数据</div>
          </div>
          <div class="card">
            <div class="card-value">{{ data.feedback_stats.useful }} / {{ data.feedback_stats.useless }}</div>
            <div class="card-label">有用 / 无用</div>
          </div>
        </div>

        <template v-if="reasonBars.length">
          <h4>差评原因分布</h4>
          <div class="bar-row" v-for="row in reasonBars" :key="row.key">
            <span class="bar-label">{{ row.label }}</span>
            <div class="bar-track">
              <div class="bar-fill warn" :style="{ width: `${row.ratio * 100}%` }" />
            </div>
            <span class="bar-count">
              {{ row.count }}<template v-if="row.share != null">（{{ pct(row.share) }}）</template>
            </span>
          </div>
        </template>

        <details class="caliber">
          <summary>口径说明</summary>
          <ul>
            <li>有用率 = 有用评价 ÷ 评价总条数；反馈覆盖率 = 有评价的终态运行 ÷ 终态运行。</li>
            <li>分母为 0 时显示「—」并注明「暂无数据」，不以 0% 误导。</li>
            <li>差评原因按当前有效评价统计（同一运行重复评价只计最后一次）。</li>
          </ul>
        </details>
      </section>

      <!-- ============ 区块三：AI 评估结论（黄金集） ============ -->
      <section class="panel">
        <div class="panel-head">
          <h3>AI 评估结论</h3>
          <span class="scope-tag ai">黄金集评估结论（独立标准答案比对）</span>
        </div>

        <template v-if="latest">
          <div class="cards">
            <div class="card">
              <div class="card-value">
                <span :class="latest.pass ? 'badge-pass' : 'badge-fail'">
                  {{ latest.pass ? '达到发布门槛' : '未达发布门槛' }}
                </span>
              </div>
              <div class="card-label">门槛对比（{{ latest.eval_run_id }}）</div>
            </div>
            <div class="card">
              <div class="card-value">{{ pct(latest.overall_match_rate) }}</div>
              <div class="card-label">综合匹配率（门槛 ≥ {{ pct(latest.thresholds.overall) }}）</div>
            </div>
            <div class="card">
              <div class="card-value">{{ latest.struct_failure_count === 0 ? '100%' : '未达标' }}</div>
              <div class="card-label">结构输出合格率（门槛 {{ pct(latest.thresholds.struct) }}，失败 {{ latest.struct_failure_count }} 次）</div>
            </div>
            <div class="card">
              <div class="card-value">{{ latest.refusal.total > 0 ? pct(latest.refusal.match / latest.refusal.total) : '—' }}</div>
              <div class="card-label">
                拒答正确率（门槛 {{ pct(latest.thresholds.refusal) }}，{{ latest.refusal.match }}/{{ latest.refusal.total }}）
              </div>
            </div>
          </div>

          <table class="meta-table">
            <tbody>
              <tr><th>Prompt</th><td>{{ latest.prompt.prompt_id }}@{{ latest.prompt.version }}（sha256：{{ latest.prompt.sha256_prefix }}…）</td></tr>
              <tr><th>模型</th><td>{{ latest.model_id }}</td></tr>
              <tr><th>测试集</th><td>{{ latest.test_set }}（{{ latest.total_cases }} 条）</td></tr>
              <tr><th>生成时间</th><td>{{ fmtTime(latest.generated_at) }}</td></tr>
              <tr><th>历史登记</th><td>共 {{ data.eval_summary.history_count }} 条（保留历次可比，append-only）</td></tr>
            </tbody>
          </table>
        </template>

        <div v-else class="empty-inline">
          <p>暂无 AI 评估登记</p>
          <p class="muted small">
            跑完黄金集评估（evals/runners/evaluate_model.py）后，将其产物 JSON 通过
            POST /api/v1/evals/import 登记，即可在此查看与发布门槛的对比
          </p>
        </div>

        <details class="caliber">
          <summary>口径说明</summary>
          <ul>
            <li>本区为黄金集评估结论（评估脚本对独立标准答案逐条比对），与上方运行统计口径不同。</li>
            <li>发布门槛（09 号评估报告）：结构输出合格率 100%、拒答正确率 100%、综合匹配率 ≥ 95%。</li>
            <li>登记为全局实验记录（append-only 只增不改），不随数据集删除而删除；展示 prompt 版本 + sha256 前 8 位 + 测试集规模 + 生成时间以保证证据可追溯。</li>
            <li>「最近一次登记」为全部历史口径，不随上方时间筛选隐藏。</li>
          </ul>
        </details>
      </section>
    </template>
  </div>
</template>

<style scoped>
.eval-view h2 { margin: 0; font-size: 16px; color: #1f2d3d; }
.toolbar {
  display: flex; align-items: center; gap: 12px; flex-wrap: wrap;
  margin-bottom: 16px;
}
.panel {
  background: #fff; border: 1px solid #ebeef5; border-radius: 8px;
  padding: 16px; margin-bottom: 16px;
}
.panel-head {
  display: flex; align-items: baseline; gap: 12px; flex-wrap: wrap;
  margin-bottom: 12px;
}
.panel-head h3 { margin: 0; font-size: 15px; color: #1f2d3d; }
.scope-tag {
  font-size: 12px; color: #e6a23c; background: #fdf6ec;
  padding: 2px 8px; border-radius: 10px;
}
.scope-tag.ai { color: #409eff; background: #ecf5ff; }
.cards {
  display: flex; gap: 12px; flex-wrap: wrap; margin-bottom: 12px;
}
.card {
  flex: 1 1 130px; min-width: 130px;
  background: #f5f7fa; border-radius: 6px; padding: 12px;
  text-align: center;
}
.card-value { font-size: 20px; font-weight: 600; color: #1f2d3d; }
.card-value.na { color: #c0c4cc; }
.card-label { font-size: 12px; color: #909399; margin-top: 4px; }
.card-note { font-size: 11px; color: #c0c4cc; margin-top: 2px; }
h4 { margin: 14px 0 8px; font-size: 13px; color: #606266; }
.bar-row {
  display: flex; align-items: center; gap: 8px; margin-bottom: 6px;
}
.bar-label {
  width: 150px; flex-shrink: 0; font-size: 12px; color: #606266;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.bar-track {
  flex: 1; height: 14px; background: #f0f2f5; border-radius: 7px; overflow: hidden;
}
.bar-fill { height: 100%; background: #409eff; border-radius: 7px; min-width: 2px; }
.bar-fill.warn { background: #f56c6c; }
.bar-count { width: 110px; flex-shrink: 0; font-size: 12px; color: #606266; }
.badge-pass { color: #67c23a; font-size: 15px; }
.badge-fail { color: #f56c6c; font-size: 15px; }
.meta-table { margin-top: 12px; font-size: 13px; border-collapse: collapse; }
.meta-table th {
  text-align: left; color: #909399; font-weight: normal;
  padding: 4px 16px 4px 0; white-space: nowrap;
}
.meta-table td { color: #303133; padding: 4px 0; }
.caliber { margin-top: 12px; font-size: 12px; color: #909399; }
.caliber summary { cursor: pointer; color: #409eff; }
.caliber ul { margin: 8px 0 0; padding-left: 18px; line-height: 1.8; }
.empty-state {
  background: #fff; border: 1px dashed #dcdfe6; border-radius: 8px;
  padding: 48px; text-align: center; color: #606266;
}
.empty-inline {
  background: #fafafa; border-radius: 6px; padding: 24px; text-align: center;
}
.muted { color: #c0c4cc; }
.small { font-size: 12px; }
</style>
