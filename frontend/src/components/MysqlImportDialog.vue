<script setup lang="ts">
import { ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import type { MysqlTableInfo, MysqlPreview } from '../api/mysql'
import {
  testConnection,
  listMysqlTables,
  previewMysqlTable,
  importMysqlTable,
} from '../api/mysql'

// FR-067（DP-102）：MySQL 本地数据源导入弹窗
// 测试连接 → 选表 → 预览 → 导入；连接参数仅存服务端 .env，前端不接触密码

const props = defineProps<{ visible: boolean }>()
const emit = defineEmits<{
  (e: 'update:visible', val: boolean): void
  (e: 'succeeded', datasetId: string): void
}>()

const connecting = ref(false)
const connected = ref(false)
const connectError = ref<string | null>(null)
const tables = ref<MysqlTableInfo[]>([])
const selectedTable = ref<string>('')
const preview = ref<MysqlPreview | null>(null)
const previewLoading = ref(false)
const datasetName = ref('')
const importing = ref(false)
const importError = ref<string | null>(null)

watch(
  () => props.visible,
  (v: boolean) => {
    if (v) {
      connected.value = false
      connectError.value = null
      tables.value = []
      selectedTable.value = ''
      preview.value = null
      importError.value = null
      doTestConnection()
    }
  },
)

async function doTestConnection() {
  connecting.value = true
  connectError.value = null
  try {
    await testConnection()
    connected.value = true
    const list = await listMysqlTables()
    tables.value = list.tables
    if (tables.value.length === 0) {
      connectError.value = '已连接，但当前库中没有可见数据表'
    }
  } catch (e) {
    connected.value = false
    const err = e as { message?: string }
    connectError.value =
      err?.message ||
      '连接失败：请确认服务端 .env 已配置 DATAPILOT_MYSQL_HOST/USER/PASSWORD'
  } finally {
    connecting.value = false
  }
}

async function doPreview() {
  if (!selectedTable.value) return
  previewLoading.value = true
  importError.value = null
  try {
    preview.value = await previewMysqlTable('', selectedTable.value, 20)
    if (!datasetName.value) datasetName.value = selectedTable.value
  } catch (e) {
    importError.value = (e as Error).message
  } finally {
    previewLoading.value = false
  }
}

function onSelectTable(row: MysqlTableInfo) {
  selectedTable.value = row.table_name
  preview.value = null
  datasetName.value = row.table_name
}

async function doImport() {
  if (!selectedTable.value) {
    ElMessage.warning('请先选择数据表')
    return
  }
  if (!datasetName.value.trim()) {
    ElMessage.warning('请填写数据集名称')
    return
  }
  importing.value = true
  importError.value = null
  try {
    const result = await importMysqlTable(
      '',
      selectedTable.value,
      datasetName.value.trim(),
    )
    ElMessage.success(
      `导入成功：${result.row_count} 行 × ${result.column_count} 列`,
    )
    emit('succeeded', result.dataset_id)
    close()
  } catch (e) {
    // 拦截器已统一转错误对象，真实原因在 .message 上
    importError.value = (e as Error).message
  } finally {
    importing.value = false
  }
}

function close() {
  emit('update:visible', false)
}
</script>

<template>
  <el-dialog
    :model-value="props.visible"
    @update:model-value="(v: boolean) => emit('update:visible', v)"
    title="从 MySQL 导入（本地只读快照）"
    width="720px"
    :close-on-click-modal="false"
  >
    <div class="conn-status">
      <template v-if="connecting">
        <el-tag size="small" type="info">正在连接 MySQL…</el-tag>
      </template>
      <template v-else-if="connected">
        <el-tag size="small" type="success">已连接本地 MySQL</el-tag>
        <span class="muted-small">
          连接参数在服务端 .env 配置（DATAPILOT_MYSQL_*），仅只读快照导入，不修改数据库
        </span>
      </template>
      <template v-else>
        <el-tag size="small" type="danger">连接失败</el-tag>
        <span class="muted-small">{{ connectError }}</span>
      </template>
    </div>

    <div v-if="connected && tables.length > 0" class="table-list">
      <div class="section-title">选择数据表（{{ tables.length }} 张）：</div>
      <el-table
        :data="tables"
        highlight-current-row
        max-height="240"
        stripe
        @current-change="(row: MysqlTableInfo | null) => row && onSelectTable(row)"
      >
        <el-table-column label="表名" prop="table_name" min-width="200" />
        <el-table-column label="行数（估计）" prop="estimated_rows" width="120" />
        <el-table-column label="列数" prop="column_count" width="80" />
      </el-table>
      <div class="muted-small">
        行数为数据库统计估计值；导入上限 100000 行，超限将拒绝
      </div>
    </div>

    <div v-if="selectedTable" class="preview-area">
      <div class="section-title">
        预览「{{ selectedTable }}」前 20 行
        <el-button size="small" :loading="previewLoading" @click="doPreview">
          {{ preview ? '重新预览' : '加载预览' }}
        </el-button>
      </div>
      <template v-if="preview">
        <el-table :data="preview.rows" size="small" max-height="260" stripe>
          <el-table-column
            v-for="col in preview.columns"
            :key="col"
            :label="col"
            :prop="String(preview.columns.indexOf(col))"
            min-width="110"
          />
        </el-table>
        <div class="muted-small">共返回 {{ preview.row_count }} 行</div>
      </template>
    </div>

    <div v-if="selectedTable" class="confirm-form">
      <el-input v-model="datasetName" placeholder="数据集名称" maxlength="64" />
    </div>

    <div v-if="importError" class="error-msg">{{ importError }}</div>

    <template #footer>
      <el-button @click="close">取消</el-button>
      <el-button
        type="primary"
        :disabled="!selectedTable"
        :loading="importing"
        @click="doImport"
      >
        导入为数据集
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.muted-small { font-size: 12px; color: #909399; }
.conn-status { display: flex; align-items: center; gap: 8px; margin-bottom: 12px; }
.section-title {
  font-size: 13px; font-weight: 600; margin: 12px 0 8px; color: #409eff;
  display: flex; align-items: center; gap: 8px;
}
.preview-area { margin-top: 4px; }
.confirm-form { margin-top: 12px; }
.error-msg { color: #f56c6c; font-size: 13px; margin-top: 8px; }
</style>
