<script setup lang="ts">
import type { RunState } from '../api/runs'

const props = defineProps<{
  state: RunState
  error: {
    code: string
    message: string
    suggestion?: string
    retried?: boolean
  } | null
  apiError: string | null
}>()

const header = (() => {
  switch (props.state) {
    case 'FAILED': return { title: '查询执行失败', type: 'error', color: '#f56c6c' }
    case 'TIMED_OUT': return { title: '查询超时', type: 'error', color: '#f56c6c' }
    case 'REFUSED': return { title: '已拒绝：超出能力或安全边界', type: 'warning', color: '#e6a23c' }
    default: return { title: '执行异常', type: 'error', color: '#f56c6c' }
  }
})()

const defaultTip: Record<string, string> = {
  FAILED: '查询在某个阶段未能完成。你可以修改问题后重试，或查看执行记录。',
  TIMED_OUT: '查询超过 15 秒已终止。可缩小时间范围、增加过滤条件后重试。',
  REFUSED: '该请求涉及只读边界之外的操作、未声明的数据关联或超出能力范围。你可以改写为当前数据范围内的只读问题。',
}
</script>

<template>
  <div class="error-card" :style="{ borderLeftColor: header.color }">
    <div class="error-title">
      <el-icon :size="18"><warning-filled /></el-icon>
      <span>{{ header.title }}</span>
    </div>
    <div v-if="error?.message" class="error-detail">
      <strong>原因：</strong>{{ error.message }}
      <span v-if="error?.code" class="error-code"> ({{ error.code }})</span>
    </div>
    <div v-else-if="apiError" class="error-detail">
      <strong>原因：</strong>{{ apiError }}
    </div>
    <div v-if="error?.retried" class="error-tip">已自动重试 1 次仍失败。</div>
    <div class="error-tip">{{ error?.suggestion ?? defaultTip[state] ?? '你可以修改问题后重试。' }}</div>
  </div>
</template>

<style scoped>
.error-card {
  background: #fdf6ec;
  border: 1px solid #faecd8;
  border-left: 3px solid #e6a23c;
  border-radius: 4px;
  padding: 12px 16px;
}
.error-title {
  display: flex; align-items: center; gap: 6px;
  font-weight: 600; color: #1f2d3d; margin-bottom: 6px;
}
.error-detail { color: #606266; font-size: 13px; margin-bottom: 4px; }
.error-code { color: #909399; font-family: monospace; font-size: 12px; }
.error-tip { color: #909399; font-size: 12px; }
</style>
