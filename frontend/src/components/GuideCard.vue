<script setup lang="ts">
import { computed } from 'vue'
import { InfoFilled, WarningFilled } from '@element-plus/icons-vue'

/**
 * DP-056 跨域引导卡 / 边界拒答卡（UI-C14）。
 * - JOIN_NOT_DECLARED → 引导卡：引导去声明数据关联，不执行查询。
 * - JOIN_NOT_SUPPORTED → 边界拒答卡：超出受控关联能力，说明边界口径。
 * 其他错误码不进入本组件，仍走 ErrorCard 原有展示。
 */
const props = defineProps<{
  error: {
    code: string
    message: string
    suggestion?: string
    retried?: boolean
  } | null
}>()

const emit = defineEmits<{
  (e: 'go-declare'): void
  (e: 'edit-question'): void
  (e: 'show-scope'): void
}>()

const isDeclare = computed(() => props.error?.code === 'JOIN_NOT_DECLARED')
const title = computed(() => (isDeclare.value ? '需要先声明数据关联' : '超出受控关联能力'))
</script>

<template>
  <div class="guide-card" :class="isDeclare ? 'guide-declare' : 'guide-boundary'">
    <div class="guide-title">
      <el-icon :size="18">
        <InfoFilled v-if="isDeclare" />
        <WarningFilled v-else />
      </el-icon>
      <span>{{ title }}</span>
      <span v-if="error?.code" class="guide-code">({{ error.code }})</span>
    </div>

    <!-- 跨域引导卡：说明 + 三个引导动作 -->
    <template v-if="isDeclare">
      <div v-if="error?.message" class="guide-detail">
        <strong>原因：</strong>{{ error.message }}
      </div>
      <div v-if="error?.suggestion" class="guide-tip">{{ error.suggestion }}</div>
      <div class="guide-actions">
        <el-button type="primary" size="small" @click="emit('go-declare')">去声明关联</el-button>
        <el-button size="small" @click="emit('edit-question')">修改问题</el-button>
        <el-button size="small" @click="emit('show-scope')">查看当前范围</el-button>
      </div>
    </template>

    <!-- 边界拒答卡：只解释受控关联能力边界 -->
    <template v-else>
      <div class="guide-detail">
        最多同时关联 3 份数据集、仅支持等值关联；请收窄问题或分两次提问。
      </div>
    </template>
  </div>
</template>

<style scoped>
.guide-card {
  border: 1px solid #ebeef5;
  border-left: 3px solid #409eff;
  border-radius: 4px;
  padding: 12px 16px;
  background: #ecf5ff;
}
.guide-card.guide-boundary {
  background: #fdf6ec;
  border: 1px solid #faecd8;
  border-left: 3px solid #e6a23c;
}
.guide-title {
  display: flex; align-items: center; gap: 6px;
  font-weight: 600; color: #1f2d3d; margin-bottom: 6px;
}
.guide-declare .guide-title .el-icon { color: #409eff; }
.guide-boundary .guide-title .el-icon { color: #e6a23c; }
.guide-code { color: #909399; font-family: monospace; font-size: 12px; font-weight: 400; }
.guide-detail { color: #606266; font-size: 13px; margin-bottom: 4px; line-height: 1.6; }
.guide-tip { color: #909399; font-size: 12px; line-height: 1.6; }
.guide-actions { display: flex; gap: 8px; margin-top: 10px; }
</style>
