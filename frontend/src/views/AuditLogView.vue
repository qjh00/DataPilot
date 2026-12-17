<script setup lang="ts">
/**
 * DP-122 P-08 审计日志页（前端，对接 DP-119 后端 API，零后端改动）。
 * 仅管理员可达：非 admin 直访显示就地 403 提示，不发列表请求、不跳转（与 DP-121 同口径）。
 * 只增不删不改：无编辑/删除/导出入口（UX-T46 / AR-T23，后端本就无写通路）。
 */
import { ref, reactive, computed, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { listAuditLogs, type AuditLogItem, type AuditResult } from '../api/audit'
import { listUsers, type UserRow } from '../api/users'
import { getBeijingDateTimePresentation, beijingDateTimeToUtcIso } from '../utils/dateTime'
import { useAuthStore } from '../stores/auth'

const auth = useAuthStore()
const isAdmin = computed(() => auth.user?.role === 'admin')

/** action 中文映射（与后端 audit_service.py ACTION_* 常量一一对应；未知 action 兜底原文） */
const ACTION_LABELS: Record<string, string> = {
  'dataset.create': '上传数据集',
  'dataset.delete': '删除数据集',
  'dataset.replace': '替换/刷新数据集',
  'dataset.field_type.update': '修改字段类型',
  'dataset.share.update': '变更共享设置',
  'metric.create': '新建指标',
  'metric.create_from_template': '从模板创建指标',
  'metric.update': '修改指标',
  'metric.delete': '删除指标',
  'report.generate': '生成报告',
  'export.create': '导出结果',
  'auth.login': '登录',
  'auth.logout': '退出登录',
  'auth.password_change': '修改口令',
  'user.create': '创建账号',
  'user.disable': '停用账号',
  'user.enable': '启用账号',
  'user.role.update': '变更角色',
  'user.password.reset': '修改他人口令',
}
function actionLabel(action: string): string {
  return ACTION_LABELS[action] ?? action
}

const RESULT_LABEL: Record<AuditResult, string> = {
  success: '成功',
  fail: '失败',
  pending: '待处理',
}
const RESULT_TAG_TYPE: Record<AuditResult, 'success' | 'danger' | 'warning'> = {
  success: 'success',
  fail: 'danger',
  pending: 'warning',
}
/** 表格 row 为 any，用函数收窄类型，避免 TS7053 索引报错 */
function resultTagType(r: string): 'success' | 'danger' | 'warning' | 'info' {
  return RESULT_TAG_TYPE[r as AuditResult] ?? 'info'
}
function resultLabelText(r: string): string {
  return RESULT_LABEL[r as AuditResult] ?? r
}

const PAGE_SIZE = 50 // 对齐后端 limit 默认值

// ---- 筛选状态 ----
const dateRange = ref<[string, string] | null>(null)
const filters = reactive({
  actor_user_id: '',
  action: '',
  result: '' as '' | AuditResult,
})
const users = ref<UserRow[]>([])

// ---- 列表状态 ----
const logs = ref<AuditLogItem[]>([])
const total = ref(0)
const page = ref(1)
const loading = ref(false)
const error = ref('')

// ---- 详情抽屉 ----
const detailVisible = ref(false)
const currentDetail = ref<AuditLogItem | null>(null)

function buildParams() {
  const params: Parameters<typeof listAuditLogs>[0] = {
    limit: PAGE_SIZE,
    offset: (page.value - 1) * PAGE_SIZE,
  }
  // 日期选择器固定输出北京时间字符串，避免访问者本机时区造成二次换算。
  if (dateRange.value?.[0]) {
    const start = beijingDateTimeToUtcIso(dateRange.value[0])
    if (start) params.created_from = start
  }
  if (dateRange.value?.[1]) {
    const end = beijingDateTimeToUtcIso(dateRange.value[1])
    if (end) params.created_to = end
  }
  if (filters.actor_user_id) params.actor_user_id = filters.actor_user_id
  if (filters.action) params.action = filters.action
  if (filters.result) params.result = filters.result
  return params
}

async function loadLogs() {
  loading.value = true
  error.value = ''
  try {
    const res = await listAuditLogs(buildParams())
    logs.value = res.items
    total.value = res.total
  } catch (e) {
    const msg = e instanceof Error ? e.message : '加载审计日志失败'
    error.value = msg
    logs.value = []
    total.value = 0
    ElMessage.error(msg)
  } finally {
    loading.value = false
  }
}

async function loadUsers() {
  try {
    users.value = await listUsers()
  } catch {
    // 操作人下拉加载失败不阻塞列表（同角色本应成功，失败仅降级为无下拉）
    users.value = []
  }
}

function onSearch() {
  page.value = 1
  loadLogs()
}

function onReset() {
  dateRange.value = null
  filters.actor_user_id = ''
  filters.action = ''
  filters.result = ''
  page.value = 1
  loadLogs()
}

function onPageChange(p: number) {
  page.value = p
  loadLogs()
}

function openDetail(row: AuditLogItem) {
  currentDetail.value = row
  detailVisible.value = true
}

function formatTime(iso: string): string {
  return getBeijingDateTimePresentation(iso).text
}

function targetText(row: AuditLogItem): string {
  if (!row.target_type) return '-'
  return `${row.target_type}:${row.target_id ?? ''}`
}

/** detail 值美化：对象/数组 → JSON 缩进，其余 → 字符串 */
function formatDetailValue(val: unknown): string {
  if (val === null || val === undefined) return ''
  if (typeof val === 'object') {
    try {
      return JSON.stringify(val, null, 2)
    } catch {
      return String(val)
    }
  }
  return String(val)
}

const detailEntries = computed(() => {
  const d = currentDetail.value?.detail
  if (!d || typeof d !== 'object') return [] as Array<{ key: string; value: string }>
  return Object.entries(d).map(([k, v]) => ({ key: k, value: formatDetailValue(v) }))
})

onMounted(() => {
  if (!isAdmin.value) return
  loadUsers()
  loadLogs()
})
</script>

<template>
  <div class="audit-view">
    <!-- 非管理员：就地 403，不发请求不跳转 -->
    <el-card v-if="!isAdmin" class="denied-card" shadow="never">
      <el-result icon="warning" title="没有权限访问审计日志" sub-title="如需权限请联系管理员" />
    </el-card>

    <template v-else>
      <!-- 筛选栏 -->
      <el-card class="filter-card" shadow="never">
        <el-form :inline="true" @submit.prevent>
          <el-form-item label="时间范围（北京时间）">
            <el-date-picker
              v-model="dateRange"
              type="datetimerange"
              range-separator="至"
              start-placeholder="开始时间"
              end-placeholder="结束时间"
              value-format="YYYY-MM-DD HH:mm:ss"
            />
          </el-form-item>
          <el-form-item label="操作人">
            <el-select v-model="filters.actor_user_id" placeholder="全部" clearable style="width: 160px">
              <el-option v-for="u in users" :key="u.user_id" :label="u.username" :value="u.user_id" />
            </el-select>
          </el-form-item>
          <el-form-item label="动作类型">
            <el-select v-model="filters.action" placeholder="全部" clearable style="width: 180px">
              <el-option
                v-for="(label, key) in ACTION_LABELS"
                :key="key"
                :label="label"
                :value="key"
              />
            </el-select>
          </el-form-item>
          <el-form-item label="结果">
            <el-select v-model="filters.result" placeholder="全部" clearable style="width: 120px">
              <el-option label="成功" value="success" />
              <el-option label="失败" value="fail" />
              <el-option label="待处理" value="pending" />
            </el-select>
          </el-form-item>
          <el-form-item>
            <el-button type="primary" @click="onSearch">查询</el-button>
            <el-button @click="onReset">重置</el-button>
          </el-form-item>
        </el-form>
      </el-card>

      <!-- 错误态 -->
      <el-card v-if="error && !loading" class="error-card" shadow="never">
        <el-result icon="error" title="加载失败" :sub-title="error">
          <template #extra>
            <el-button type="primary" @click="loadLogs">重试</el-button>
          </template>
        </el-result>
      </el-card>

      <!-- 列表 -->
      <el-card v-else class="table-card" shadow="never">
        <el-table v-loading="loading" :data="logs" stripe style="width: 100%">
          <el-table-column prop="created_at" label="时间（北京时间）" width="190">
            <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
          </el-table-column>
          <el-table-column label="操作人" width="140">
            <template #default="{ row }">
              <span v-if="row.actor_username">{{ row.actor_username }}</span>
              <span v-else style="color: #c0c4cc">未知</span>
            </template>
          </el-table-column>
          <el-table-column label="动作" width="150">
            <template #default="{ row }">{{ actionLabel(row.action) }}</template>
          </el-table-column>
          <el-table-column label="对象" min-width="180">
            <template #default="{ row }">{{ targetText(row) }}</template>
          </el-table-column>
          <el-table-column label="结果" width="100">
            <template #default="{ row }">
              <el-tag :type="resultTagType(row.result)">{{ resultLabelText(row.result) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="详情" width="90" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" @click="openDetail(row)">查看</el-button>
            </template>
          </el-table-column>
          <template #empty>
            <el-empty description="暂无审计记录" />
          </template>
        </el-table>

        <div v-if="total > 0" class="pagination-wrap">
          <el-pagination
            :current-page="page"
            :page-size="PAGE_SIZE"
            :total="total"
            layout="total, prev, pager, next"
            @current-change="onPageChange"
          />
        </div>
      </el-card>

      <!-- 详情抽屉：只读，无编辑/删除/导出 -->
      <el-drawer v-model="detailVisible" title="审计详情" size="40%" direction="rtl">
        <div v-if="currentDetail" class="detail-body">
          <el-descriptions :column="1" border>
            <el-descriptions-item label="时间">{{ formatTime(currentDetail.created_at) }}</el-descriptions-item>
            <el-descriptions-item label="操作人">{{ currentDetail.actor_username ?? '未知' }}</el-descriptions-item>
            <el-descriptions-item label="动作">{{ actionLabel(currentDetail.action) }}</el-descriptions-item>
            <el-descriptions-item label="对象">{{ targetText(currentDetail) }}</el-descriptions-item>
            <el-descriptions-item label="结果">
              <el-tag :type="RESULT_TAG_TYPE[currentDetail.result]">{{ RESULT_LABEL[currentDetail.result] }}</el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="记录 ID">{{ currentDetail.id }}</el-descriptions-item>
          </el-descriptions>
          <div class="detail-section-title">详情（detail）</div>
          <div v-if="detailEntries.length === 0" class="detail-empty">无详情</div>
          <div v-else class="detail-kv">
            <div v-for="entry in detailEntries" :key="entry.key" class="detail-row">
              <div class="detail-key">{{ entry.key }}</div>
              <pre class="detail-value">{{ entry.value }}</pre>
            </div>
          </div>
        </div>
      </el-drawer>
    </template>
  </div>
</template>

<style scoped>
.audit-view {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.filter-card :deep(.el-form-item) {
  margin-bottom: 0;
}
.pagination-wrap {
  display: flex;
  justify-content: flex-end;
  margin-top: 16px;
}
.detail-body {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.detail-section-title {
  font-weight: 600;
  color: #303133;
  margin-top: 8px;
}
.detail-empty {
  color: #909399;
  font-size: 13px;
}
.detail-kv {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.detail-row {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.detail-key {
  font-size: 13px;
  color: #606266;
  font-weight: 500;
}
.detail-value {
  margin: 0;
  padding: 8px 12px;
  background: #f5f7fa;
  border-radius: 4px;
  font-size: 12px;
  color: #303133;
  white-space: pre-wrap;
  word-break: break-all;
  font-family: 'SFMono-Regular', Consolas, monospace;
}
</style>
