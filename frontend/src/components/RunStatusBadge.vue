<script setup lang="ts">
/**
 * DP-017：Run 状态胶囊。
 * 11 种状态 → Element Plus Tag 不同颜色。
 */

import { computed } from 'vue'

const props = defineProps<{
  state: string
}>()

interface StateMeta {
  type: 'success' | 'info' | 'warning' | 'danger' | 'primary'
  label: string
}

const RUNNING = new Set(['CREATED', 'PARSING', 'GENERATING', 'VALIDATING', 'EXECUTING', 'VERIFYING'])

const meta = computed<StateMeta>(() => {
  switch (props.state) {
    case 'SUCCEEDED':  return { type: 'success', label: '成功' }
    case 'EMPTY':      return { type: 'info',    label: '空结果' }
    case 'REFUSED':    return { type: 'warning', label: '拒答' }
    case 'TIMED_OUT':  return { type: 'warning', label: '超时' }
    case 'FAILED':     return { type: 'danger',  label: '失败' }
    default:
      if (RUNNING.has(props.state)) return { type: 'primary', label: '运行中' }
      return { type: 'info', label: props.state }
  }
})
</script>

<template>
  <el-tag :type="meta.type" size="small" effect="light">
    {{ meta.label }}
  </el-tag>
</template>
