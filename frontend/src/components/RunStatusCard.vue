<script setup lang="ts">
import { computed } from 'vue'
import type { RunState, RunEvent } from '../api/runs'

const props = defineProps<{
  state: RunState
  elapsedMs: number | null
  events: RunEvent[]
}>()

const PHASE_ORDER: RunState[] = [
  'CREATED', 'PARSING', 'GENERATING', 'VALIDATING', 'EXECUTING', 'VERIFYING',
]

const phaseLabel: Record<string, string> = {
  CREATED: '已创建运行',
  PARSING: '正在理解问题',
  GENERATING: '正在生成只读查询',
  VALIDATING: '正在检查只读性、字段范围和资源限制',
  EXECUTING: '正在执行只读查询',
  VERIFYING: '正在核对结果与证据',
}

const resultLabel: Record<string, { text: string; type: string }> = {
  SUCCEEDED: { text: '查询完成，可查看结果与证据', type: 'success' },
  EMPTY: { text: '查询完成，无符合条件的数据', type: 'info' },
  REFUSED: { text: '已拒绝：超出能力或安全边界', type: 'warning' },
  TIMED_OUT: { text: '查询超时（超过 15 秒）', type: 'danger' },
  FAILED: { text: '查询失败', type: 'danger' },
}

const isTerminal = computed(() => resultLabel[props.state] != null)

const activePhaseIndex = computed(() => {
  const idx = PHASE_ORDER.indexOf(props.state)
  if (idx >= 0) return idx
  // 终态：显示到最后一步
  return PHASE_ORDER.length - 1
})

const elapsedText = computed(() => {
  if (props.elapsedMs == null) return '0.0s'
  return (props.elapsedMs / 1000).toFixed(1) + 's'
})
</script>

<template>
  <div class="status-card" :class="{ terminal: isTerminal }">
    <!-- 进行中：展示阶段条 -->
    <div v-if="!isTerminal" class="phase-track">
      <div
        v-for="(p, i) in PHASE_ORDER"
        :key="p"
        class="phase"
        :class="{
          done: i < activePhaseIndex,
          active: i === activePhaseIndex,
          pending: i > activePhaseIndex,
        }"
      >
        <div class="phase-dot"></div>
        <div class="phase-label">{{ phaseLabel[p] }}</div>
      </div>
    </div>

    <!-- 终态：展示结果 -->
    <div v-else class="terminal-result">
      <el-tag
        :type="resultLabel[state].type as any"
        effect="light"
        size="large"
      >
        {{ resultLabel[state].text }}
      </el-tag>
    </div>

    <div class="status-footer">
      <span class="elapsed">耗时 {{ elapsedText }}</span>
      <span class="state-badge">当前: {{ state }}</span>
    </div>
  </div>
</template>

<style scoped>
.status-card {
  background: #fff;
  border: 1px solid #ebeef5;
  border-radius: 6px;
  padding: 12px 16px;
}
.phase-track {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.phase {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border-radius: 16px;
  font-size: 12px;
  background: #f5f7fa;
  color: #909399;
}
.phase.active {
  background: #ecf5ff;
  color: #409eff;
  border: 1px solid #b3d8ff;
}
.phase.done {
  background: #f0f9eb;
  color: #67c23a;
}
.phase-dot {
  width: 6px; height: 6px; border-radius: 50%;
  background: #c0c4cc;
}
.phase.active .phase-dot { background: #409eff; animation: pulse 1s infinite; }
.phase.done .phase-dot { background: #67c23a; }
@keyframes pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.5; }
}

.terminal-result {
  padding: 8px 0;
}

.status-footer {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-top: 10px;
  font-size: 12px;
  color: #909399;
}
.state-badge {
  font-family: monospace;
  background: #f5f7fa;
  padding: 2px 6px;
  border-radius: 3px;
}
</style>
