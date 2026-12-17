<script setup lang="ts">
import { useRouter } from 'vue-router'

const router = useRouter()
</script>

<template>
  <section class="not-found" aria-labelledby="not-found-title">
    <el-result icon="warning" title="页面不存在" sub-title="请检查访问地址，或从下方返回可用功能。">
      <template #extra>
        <el-button type="primary" @click="router.push('/datasets')">返回数据集</el-button>
        <el-button @click="router.push('/analysis')">进入分析</el-button>
      </template>
    </el-result>
  </section>
</template>

<style scoped>
.not-found {
  display: flex;
  justify-content: center;
  padding: 48px 16px;
}
</style>
