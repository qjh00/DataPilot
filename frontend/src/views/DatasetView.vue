<script setup lang="ts">
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import UploadDialog from '../components/UploadDialog.vue'
import MysqlImportDialog from '../components/MysqlImportDialog.vue'
import { useDatasetStore } from '../stores/dataset'
import { useAuthStore } from '../stores/auth'
import { deleteDataset, listRelations, renameDataset } from '../api/datasets'

const route = useRoute()
const router = useRouter()
const ds = useDatasetStore()
const auth = useAuthStore()
/** viewer 隐藏上传/删除类写操作入口（D-UX2，仅体验优化，权限以服务端 403 为准） */
const isViewer = computed(() => auth.user?.role === 'viewer')

const uploadDialogVisible = ref(false)
const mysqlDialogVisible = ref(false)
const loadingUpload = ref(false)
const narrowViewport = ref(false)
let viewportQuery: MediaQueryList | null = null

function syncViewport(event?: MediaQueryListEvent) {
  narrowViewport.value = event?.matches ?? window.matchMedia('(max-width: 768px)').matches
}

onMounted(() => {
  void ds.loadDatasets()
  if (route.query.upload === '1' && !isViewer.value) {
    uploadDialogVisible.value = true
    // 清掉一次性参数，避免关闭弹窗后刷新又自动打开。
    void router.replace({ path: '/datasets' })
  }
  viewportQuery = window.matchMedia('(max-width: 768px)')
  syncViewport()
  viewportQuery.addEventListener('change', syncViewport)
})

onBeforeUnmount(() => {
  viewportQuery?.removeEventListener('change', syncViewport)
})

const businessOrSummaryList = computed(() =>
  ds.datasets.filter(d => d.kind === 'business' || d.kind === 'summary')
)
const dictionaryList = computed(() =>
  ds.datasets.filter(d => d.kind === 'dictionary')
)

function typeLabel(kind: string) {
  return kind === 'business' ? '业务数据集' : kind === 'summary' ? '汇总表' : '数据字典'
}
function canAnalyze(kind: string) { return kind !== 'dictionary' }

// DP-123：水平越权入口隐藏（D-UX2）——admin 或数据集 owner 可见写操作，
// 非 owner 的 analyst 隐藏删除/共享设置入口（仅体验优化，权限以服务端 403 为准）。
function canManage(row: { owner_user_id?: string | null }) {
  return auth.user?.role === 'admin'
    || (!!row.owner_user_id && row.owner_user_id === auth.user?.user_id)
}
// DP-123：归属 / 共享标签文案（UX P-01）。row 来自 el-table 为 any，经函数收窄避免 TS7053。
function ownerLabel(name?: string | null) { return name || '未知' }
function visibilityTagType(v?: string) { return v === 'team' ? 'success' : 'info' }
function visibilityLabel(v?: string) { return v === 'team' ? '团队共享' : '私有' }

async function afterUploadSucceeded(datasetId: string) {
  loadingUpload.value = true
  try {
    await ds.loadDatasets()
    ElMessage.success('数据集上传并导入成功')
    router.push(`/datasets/${datasetId}`)
  } finally {
    loadingUpload.value = false
  }
}

// DP-049：FR-007 删除数据集（二次确认 + 不可恢复警示，BR-037）
const deletingId = ref<string | null>(null)

interface ManageableDatasetRow {
  dataset_id: string
  name: string
  kind?: string
  owner_user_id?: string | null
}

const renameVisible = ref(false)
const renameSaving = ref(false)
const renameTarget = ref<ManageableDatasetRow | null>(null)
const renameValue = ref('')

function openRename(row: ManageableDatasetRow) {
  renameTarget.value = row
  renameValue.value = row.name
  renameVisible.value = true
}

async function submitRename() {
  const target = renameTarget.value
  const name = renameValue.value.trim()
  if (!target) return
  if (!name || name.length > 100 || /[\u0000-\u001f\u007f]/.test(name)) {
    ElMessage.warning('名称需为 1～100 个字符，且不能包含控制字符')
    return
  }
  renameSaving.value = true
  try {
    await renameDataset(target.dataset_id, name)
    renameVisible.value = false
    ElMessage.success('数据集名称已更新；数据与查询结果未改变')
    await ds.loadDatasets()
  } catch (err: any) {
    ElMessage.error(err?.message || '重命名失败')
  } finally {
    renameSaving.value = false
  }
}

function onDatasetCommand(command: string, row: ManageableDatasetRow) {
  if (command === 'rename') openRename(row)
  if (command === 'share') {
    void router.push({ path: `/datasets/${row.dataset_id}`, query: { share: '1' } })
  }
  if (command === 'delete') void onDelete(row)
}

async function onDelete(row: { dataset_id: string; name: string }) {
  // DP-053 EX-044：删除前提示将清理的关联声明数
  let relationHint = ''
  try {
    const relations = await listRelations(row.dataset_id)
    if (relations.length > 0) {
      relationHint = `以及 ${relations.length} 条数据关联声明`
    }
  } catch {
    relationHint = '以及相关数据关联声明（如有）'
  }
  try {
    await ElMessageBox.confirm(
      `将一并删除：字段与指标定义、分析数据、会话与执行记录、反馈、导出文件${relationHint}。删除后不可恢复。`,
      `删除数据集「${row.name}」`,
      {
        type: 'warning',
        confirmButtonText: '确认删除',
        cancelButtonText: '取消',
        confirmButtonClass: 'el-button--danger',
      },
    )
  } catch {
    return // 用户取消
  }
  deletingId.value = row.dataset_id
  try {
    const result = await deleteDataset(row.dataset_id)
    if (result.warnings.length > 0) {
      ElMessage.warning(`数据集已删除，但部分文件未清理：${result.warnings.join('；')}`)
    } else {
      ElMessage.success('数据集已删除（不可恢复）')
    }
    await ds.loadDatasets()
  } catch (err: any) {
    // 拦截器已把错误统一转成 DataPilotApiError，真实原因在 .message 上
    ElMessage.error(err?.message || '删除失败')
  } finally {
    deletingId.value = null
  }
}
</script>

<template>
  <div class="dataset-page">
    <div class="page-header">
      <div>
        <h2>数据集工作台</h2>
        <p class="subtitle">支持 CSV/Excel 只读分析 · 已声明关联可受控使用 · 单文件 ≤20 MB、≤100000 行</p>
      </div>
      <div class="actions">
        <el-button v-if="!isViewer" type="primary" @click="uploadDialogVisible = true" :loading="loadingUpload">
          上传 CSV/Excel
        </el-button>
        <el-button v-if="!isViewer" type="primary" plain @click="mysqlDialogVisible = true">
          从 MySQL 导入
        </el-button>
        <el-button @click="ds.loadDatasets" :loading="ds.loading">
          刷新
        </el-button>
      </div>
    </div>

    <!-- 首次加载、空数据与加载失败必须区分，避免把失败误读成“没有数据” -->
    <div v-if="ds.loading && ds.datasets.length === 0" class="state-panel" role="status" aria-live="polite">
      <el-icon class="is-loading" :size="20"><Loading /></el-icon>
      <span>正在加载数据集…</span>
    </div>

    <div v-if="ds.error" class="load-error">
      <el-alert
        type="error"
        show-icon
        :closable="false"
        title="数据集加载失败"
        :description="ds.error"
      />
      <div class="load-error-action">
        <el-button size="small" @click="ds.loadDatasets">重试</el-button>
      </div>
    </div>

    <el-empty
      v-if="!ds.loading && !ds.error && ds.datasets.length === 0"
      description="尚未加载数据。可上传 CSV/Excel 文件，或从 MySQL 导入。"
    >
      <el-button v-if="!isViewer" type="primary" @click="uploadDialogVisible = true">上传 CSV/Excel</el-button>
      <el-button v-if="!isViewer" @click="mysqlDialogVisible = true">从 MySQL 导入</el-button>
    </el-empty>

    <p v-if="narrowViewport && (businessOrSummaryList.length || dictionaryList.length)" class="table-scroll-hint">
      表格可左右滑动查看完整字段与操作。
    </p>

    <!-- 业务数据集 + 汇总表 -->
    <el-table
      v-if="businessOrSummaryList.length > 0"
      :data="businessOrSummaryList"
      style="margin-bottom: 24px"
      stripe
    >
      <el-table-column label="名称" prop="name" min-width="180" />
      <el-table-column label="类型" width="120">
        <template #default="{ row }">
          <el-tag :type="row.kind === 'summary' ? 'warning' : 'primary'" size="small">
            {{ typeLabel(row.kind) }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="行数" prop="row_count" width="100" />
      <el-table-column label="列数" prop="column_count" width="80" />
      <el-table-column label="状态" width="100">
        <template #default="{ row }">
          <el-tag :type="row.status === 'ready' ? 'success' : 'info'" size="small">
            {{ row.status === 'ready' ? '可用' : '未就绪' }}
          </el-tag>
        </template>
      </el-table-column>
      <!-- DP-123：归属与共享（UX P-01） -->
      <el-table-column label="归属" width="110">
        <template #default="{ row }">
          <span class="muted">{{ ownerLabel(row.owner_username) }}</span>
        </template>
      </el-table-column>
      <el-table-column label="共享" width="100">
        <template #default="{ row }">
          <el-tag :type="visibilityTagType(row.visibility)" size="small">
            {{ visibilityLabel(row.visibility) }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="280" :fixed="narrowViewport ? false : 'right'">
        <template #default="{ row }">
          <el-button link type="primary" @click="router.push(`/datasets/${row.dataset_id}`)">详情</el-button>
          <el-button
            v-if="row.kind === 'business'"
            link
            type="primary"
            @click="router.push({ path: `/datasets/${row.dataset_id}`, query: { tab: 'relations' } })"
          >
            关联关系
          </el-button>
          <el-button
            v-if="canAnalyze(row.kind)"
            link
            type="primary"
            :disabled="row.status !== 'ready'"
            @click="router.push(`/analysis?datasetId=${row.dataset_id}`)"
          >
            开始分析
          </el-button>
          <el-dropdown v-if="canManage(row)" trigger="click" @command="onDatasetCommand($event, row)">
            <el-button link type="primary">更多</el-button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="rename">重命名</el-dropdown-item>
                <el-dropdown-item command="share">共享设置</el-dropdown-item>
                <el-dropdown-item command="delete" divided>
                  <span class="danger-text">删除</span>
                </el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </template>
      </el-table-column>
    </el-table>

    <!-- 数据字典 -->
    <el-table v-if="dictionaryList.length > 0" :data="dictionaryList" stripe>
      <template #empty>
        <!-- 字典表不单独展示 -->
      </template>
      <el-table-column label="名称" prop="name" min-width="180" />
      <el-table-column label="类型" width="120">
        <template #default>
          <el-tag size="small">数据字典</el-tag>
        </template>
      </el-table-column>
      <!-- DP-123：归属与共享（UX P-01） -->
      <el-table-column label="归属" width="110">
        <template #default="{ row }">
          <span class="muted">{{ ownerLabel(row.owner_username) }}</span>
        </template>
      </el-table-column>
      <el-table-column label="共享" width="100">
        <template #default="{ row }">
          <el-tag :type="visibilityTagType(row.visibility)" size="small">
            {{ visibilityLabel(row.visibility) }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="300" :fixed="narrowViewport ? false : 'right'">
        <template #default="{ row }">
          <el-button link type="primary" @click="router.push(`/datasets/${row.dataset_id}`)">查看说明</el-button>
          <el-button
            v-if="canManage(row)"
            link
            type="primary"
            @click="router.push({ path: `/datasets/${row.dataset_id}`, query: { share: '1' } })"
          >
            共享设置
          </el-button>
          <el-button
            v-if="canManage(row)"
            link
            type="danger"
            :loading="deletingId === row.dataset_id"
            @click="onDelete(row)"
          >
            删除
          </el-button>
        </template>
      </el-table-column>
    </el-table>

    <el-dialog v-model="renameVisible" title="重命名数据集" width="460px">
      <el-form label-width="88px" @submit.prevent="submitRename">
        <el-form-item label="显示名称">
          <el-input
            v-model="renameValue"
            maxlength="100"
            show-word-limit
            autofocus
            @keyup.enter="submitRename"
          />
        </el-form-item>
        <p class="rename-hint">只修改页面显示名称，不改变数据、字段、数据版本和历史查询结果。</p>
      </el-form>
      <template #footer>
        <el-button @click="renameVisible = false">取消</el-button>
        <el-button type="primary" :loading="renameSaving" @click="submitRename">保存</el-button>
      </template>
    </el-dialog>

    <UploadDialog
      v-model:visible="uploadDialogVisible"
      @succeeded="afterUploadSucceeded"
    />
    <MysqlImportDialog
      v-model:visible="mysqlDialogVisible"
      @succeeded="afterUploadSucceeded"
    />
  </div>
</template>

<style scoped>
.dataset-page .page-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-end;
  flex-wrap: wrap;
  gap: 12px;
  margin-bottom: 16px;
}
.dataset-page .page-header h2 { margin: 0; }
.dataset-page .subtitle { margin: 4px 0 0; color: #909399; font-size: 13px; }
.actions { display: flex; flex-wrap: wrap; gap: 8px; }
.actions .el-button { margin-left: 0; }
.muted { color: #909399; font-size: 13px; }
.table-scroll-hint {
  margin: 0 0 8px;
  color: #909399;
  font-size: 12px;
}
.state-panel {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  min-height: 180px;
  color: #606266;
  font-size: 14px;
}
.load-error { margin-bottom: 16px; }
.load-error :deep(.el-alert__description) { overflow-wrap: anywhere; }
.load-error-action {
  display: flex;
  justify-content: flex-end;
  margin-top: 8px;
}

@media (max-width: 600px) {
  .dataset-page .page-header {
    align-items: flex-start;
  }
  .actions {
    width: 100%;
  }
}
</style>
