<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useDatasetStore } from '../stores/dataset'
import { useAuthStore } from '../stores/auth'
import {
  correctFieldType,
  createRelation,
  deleteRelation,
  getDataset,
  listDatasets,
  listRelations,
  renameDataset,
  updateDatasetVisibility,
  updateRelation,
  type DatasetDetail,
  type DatasetRelation,
  type DatasetSummary,
  type DatasetVisibility,
  type FieldCorrectionFailure,
  type FieldCorrectionImpact,
  type FieldCorrectionResult,
  type FieldTargetType,
  type RelationJoinType,
} from '../api/datasets'
import { DataPilotApiError } from '../api/client'
import { refreshDatasetFromMysql } from '../api/mysql'
import { formatBeijingDateTime } from '../utils/dateTime'
import { normalizeDatasetTab, type DatasetDetailTab } from '../utils/datasetNavigation'
import { shouldConsumeShareIntent } from '../utils/shareIntent'

const props = defineProps<{ datasetId: string }>()
const route = useRoute()
const router = useRouter()
const ds = useDatasetStore()

onMounted(() => {
  if (props.datasetId) ds.selectDataset(props.datasetId)
})

watch(() => route.params.datasetId, (newId) => {
  if (typeof newId === 'string' && newId !== ds.currentDatasetId) {
    ds.selectDataset(newId)
  }
})

const previewRows = computed(() => ds.currentPreview?.rows ?? [])
const previewCols = computed(() => ds.currentPreview?.columns ?? [])
const isDictionary = computed(() => ds.currentDetail?.kind === 'dictionary')
const supportsRelations = computed(() => ds.currentDetail?.kind === 'business')
const summary = computed(() => ds.currentDetail)
const activeTab = ref<DatasetDetailTab>(
  route.query.tab === 'relations' ? 'relations' : 'data',
)

function syncTabFromRoute() {
  const detailReady = !!summary.value
    && ds.currentDatasetId === props.datasetId
    && summary.value.dataset_id === props.datasetId
  // 全新标签页直访时，详情尚未返回；不能先把 relations 规范化成 data。
  // 等当前数据集的真实 kind 就绪后再决定是否支持该 tab。
  if (!detailReady) return
  const requested = route.query.tab
  const next = normalizeDatasetTab(requested, supportsRelations.value)
  activeTab.value = next
  // 非法值或当前数据集不支持的 tab 不仅要回退面板，也要清理 URL，
  // 避免刷新/前进后退反复进入无效深链接。
  const requestedNormalized = Array.isArray(requested) ? requested[0] : requested
  const validRaw = requested == null
    || requestedNormalized === 'data'
    || (requestedNormalized === 'fields')
    || (requestedNormalized === 'relations' && supportsRelations.value)
  if (!validRaw || (next === 'data' && requestedNormalized && requestedNormalized !== 'data')) {
    void router.replace({
      path: route.path,
      query: { ...route.query, tab: next === 'data' ? undefined : next },
    })
  }
}

function onTabChange(name: string | number) {
  const next = normalizeDatasetTab(name, supportsRelations.value)
  activeTab.value = next
  void router.replace({
    path: route.path,
    query: { ...route.query, tab: next === 'data' ? undefined : next },
  })
}

// immediate 必需：从已缓存的业务数据集进入时 supportsRelations 可能初始就是 true，
// 仅监听变化会漏掉列表“关联关系”携带的 ?tab=relations。
watch(
  [() => route.query.tab, supportsRelations, summary],
  syncTabFromRoute,
  { immediate: true },
)

// ---- DP-123 归属与共享（FR-072 / UX P-02）----
const auth = useAuthStore()
/** 水平越权入口隐藏（D-UX2）：admin 或 owner 可见写操作，非 owner analyst 隐藏 */
const canManage = computed(() => {
  if (!auth.user) return false
  if (auth.user.role === 'admin') return true
  const owner = summary.value?.owner_user_id
  return !!owner && owner === auth.user.user_id
})
function ownerLabel(name?: string | null) { return name || '未知' }
function visibilityTagType(v?: string) { return v === 'team' ? 'success' : 'info' }
function visibilityLabel(v?: string) { return v === 'team' ? '团队共享' : '私有' }

const shareVisible = ref(false)
const shareTarget = ref<DatasetVisibility>('private')
const shareSaving = ref(false)

function clearShareIntent() {
  if (route.query.share !== '1') return
  const query = { ...route.query }
  delete query.share
  void router.replace({ path: route.path, query })
}

function closeShare() {
  shareVisible.value = false
  clearShareIntent()
}

const shareIntentConsumed = ref(false)
watch(
  () => props.datasetId,
  () => { shareIntentConsumed.value = false },
)
watch(
  [() => route.query.share, summary, canManage],
  () => {
    if (!shouldConsumeShareIntent({
      share: route.query.share,
      detailReady: !!summary.value
        && ds.currentDatasetId === props.datasetId
        && summary.value.dataset_id === props.datasetId,
      canManage: canManage.value,
      consumed: shareIntentConsumed.value,
    })) return
    // 先标记再清 URL，避免 router.replace 触发第二次 watch 重复开窗。
    shareIntentConsumed.value = true
    openShare()
    clearShareIntent()
  },
  { immediate: true },
)

function openShare() {
  shareTarget.value = (summary.value?.visibility as DatasetVisibility) || 'private'
  shareVisible.value = true
}
async function applyShare() {
  const datasetId = ds.currentDatasetId
  if (!datasetId) return
  shareSaving.value = true
  try {
    const result = await updateDatasetVisibility(datasetId, shareTarget.value)
    shareVisible.value = false
    if (result.previous_visibility === result.visibility) {
      ElMessage.info('共享状态未变化')
    } else {
      ElMessage.success(
        result.visibility === 'team'
          ? '已设为团队共享（全员可见，只读）'
          : '已设为私有（仅你与管理员可见）',
      )
    }
    if (ds.currentDatasetId) await ds.selectDataset(ds.currentDatasetId)
  } catch (e) {
    ElMessage.error(e instanceof DataPilotApiError ? e.message : '共享设置失败')
  } finally {
    shareSaving.value = false
  }
}

const renameVisible = ref(false)
const renameSaving = ref(false)
const renameValue = ref('')

function openRename() {
  renameValue.value = summary.value?.name ?? ''
  renameVisible.value = true
}

async function submitRename() {
  const datasetId = ds.currentDatasetId
  const name = renameValue.value.trim()
  if (!datasetId) return
  if (!name || name.length > 100 || /[\u0000-\u001f\u007f]/.test(name)) {
    ElMessage.warning('名称需为 1～100 个字符，且不能包含控制字符')
    return
  }
  renameSaving.value = true
  try {
    await renameDataset(datasetId, name)
    renameVisible.value = false
    ElMessage.success('显示名称已更新；数据版本和查询结果未改变')
    await ds.selectDataset(datasetId)
  } catch (e) {
    ElMessage.error(e instanceof DataPilotApiError ? e.message : '重命名失败')
  } finally {
    renameSaving.value = false
  }
}

// ---- DP-031 字段类型手动修正（FR-004）----
type Detail = NonNullable<typeof summary.value>
type FieldRow = NonNullable<Detail['fields']>[number]

const TYPE_LABELS: Record<string, string> = {
  number: '数值',
  boolean: '布尔',
  date: '日期',
  text: '文本',
}
const targetOptions: Array<{ value: FieldTargetType; label: string }> = [
  { value: 'number', label: '数值' },
  { value: 'date', label: '日期' },
  { value: 'text', label: '文本' },
]

function typeLabel(type?: string): string {
  return (type && TYPE_LABELS[type]) || type || '—'
}

const fixTargets = ref<Record<string, FieldTargetType>>({})
const fixLoadingId = ref('')
const confirmVisible = ref(false)
const pendingField = ref<FieldRow | null>(null)
const impactVisible = ref(false)
const lastResult = ref<FieldCorrectionResult | null>(null)
const impacts = ref<FieldCorrectionImpact[]>([])
const failureVisible = ref(false)
const failureInfo = ref<{
  message: string
  failures: FieldCorrectionFailure[]
  failed_count: number
  total_non_null: number
} | null>(null)

function exportFailureSamples() {
  const failures = failureInfo.value?.failures ?? []
  if (!failures.length) return
  const escape = (value: unknown) => `"${String(value ?? '').replaceAll('"', '""')}"`
  const lines = [
    ['数据行号', '原始值', '失败原因'].map(escape).join(','),
    ...failures.map((f) => [f.row_no, f.value, f.reason].map(escape).join(',')),
  ]
  const blob = new Blob(['﻿' + lines.join('\r\n')], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `type-failures-${props.datasetId.slice(0, 8)}.csv`
  anchor.click()
  URL.revokeObjectURL(url)
}

function goReuploadCorrectedFile() {
  failureVisible.value = false
  router.push({ path: '/datasets', query: { upload: '1' } })
}

function startFix(field: FieldRow) {
  const target = fixTargets.value[field.id]
  if (!target) {
    ElMessage.warning('请先选择目标类型')
    return
  }
  if (target === field.effective_type) {
    ElMessage.info('目标类型与当前类型一致，无需修正')
    return
  }
  pendingField.value = field
  confirmVisible.value = true
}

async function applyFix() {
  const field = pendingField.value
  const target = field ? fixTargets.value[field.id] : undefined
  if (!field || !target) return
  fixLoadingId.value = field.id
  try {
    const datasetId = ds.currentDatasetId
    if (!datasetId) return
    const result = await correctFieldType(datasetId, field.id, target)
    confirmVisible.value = false
    lastResult.value = result
    impacts.value = result.affected_metrics
    impactVisible.value = true
    if (ds.currentDatasetId) await ds.selectDataset(ds.currentDatasetId)
  } catch (e) {
    confirmVisible.value = false
    if (e instanceof DataPilotApiError && e.code === 'FIELD_TYPE_CONVERSION_FAILED') {
      const details = (e.details ?? {}) as {
        failures?: FieldCorrectionFailure[]
        failed_count?: number
        total_non_null?: number
      }
      failureInfo.value = {
        message: e.message,
        failures: details.failures ?? [],
        failed_count: details.failed_count ?? 0,
        total_non_null: details.total_non_null ?? 0,
      }
      failureVisible.value = true
    } else if (e instanceof DataPilotApiError) {
      ElMessage.error(e.message)
    } else {
      ElMessage.error('字段类型修正失败')
    }
  } finally {
    fixLoadingId.value = ''
  }
}

async function goAnalyze() {
  if (!ds.currentDatasetId) return
  if (isDictionary.value) {
    ElMessage.warning('数据字典不可用于分析')
    return
  }
  router.push(`/analysis?datasetId=${ds.currentDatasetId}`)
}

// ---- DP-053 关联声明（FR-062 / UX §15.1）----
const isBusiness = computed(() => ds.currentDetail?.kind === 'business')
const relations = ref<DatasetRelation[]>([])
const relationLoading = ref(false)
const relationError = ref('')
let relationRequestSeq = 0
const otherDatasets = ref<DatasetSummary[]>([])
const otherFields = ref<DatasetDetail['fields']>(undefined)

const createVisible = ref(false)
const createSaving = ref(false)
const editVisible = ref(false)
const editingRelation = ref<DatasetRelation | null>(null)
const editJoinType = ref<RelationJoinType>('LEFT')
const form = ref<{
  other_dataset_id: string
  field_id: string
  other_field_id: string
  join_type: RelationJoinType
}>({ other_dataset_id: '', field_id: '', other_field_id: '', join_type: 'LEFT' })

type DetailFields = NonNullable<Detail['fields']>

function typeClassOf(raw?: string): string {
  const value = (raw ?? '').toLowerCase()
  if (['number', 'numeric', 'integer', 'int', 'float', 'real'].includes(value)) return 'number'
  if (['date', 'datetime', 'timestamp'].includes(value)) return 'date'
  return 'text'
}

const currentFields = computed(() => (ds.currentDetail?.fields ?? []) as DetailFields)

const compatibleOtherFields = computed(() => {
  const current = currentFields.value.find((f) => f.id === form.value.field_id)
  if (!current) return (otherFields.value ?? []) as DetailFields
  const cls = typeClassOf(current.effective_type)
  return (otherFields.value ?? []).filter(
    (f: FieldRow) => typeClassOf(f.effective_type) === cls,
  ) as DetailFields
})

async function loadRelations() {
  const datasetId = props.datasetId
  const detailReady = ds.currentDatasetId === datasetId
    && ds.currentDetail?.dataset_id === datasetId
  // 详情尚未就绪时先不请求；watch(summary) 会在真实 kind 可用后重试。
  // 同时使旧数据集的在途请求失效，避免关联列表串到当前数据集。
  if (!datasetId || !detailReady || !isBusiness.value) {
    relationRequestSeq++
    relations.value = []
    relationError.value = ''
    relationLoading.value = false
    return
  }
  const requestSeq = ++relationRequestSeq
  relationLoading.value = true
  relationError.value = ''
  try {
    const items = await listRelations(datasetId)
    if (requestSeq === relationRequestSeq && props.datasetId === datasetId) {
      relations.value = items
    }
  } catch (e) {
    if (requestSeq === relationRequestSeq && props.datasetId === datasetId) {
      // 请求失败不能显示成“没有关联”，否则会误导用户重复创建。
      relations.value = []
      relationError.value = e instanceof DataPilotApiError
        ? e.message : '关联关系加载失败，请稍后重试'
    }
  } finally {
    if (requestSeq === relationRequestSeq) relationLoading.value = false
  }
}

function otherSide(relation: DatasetRelation) {
  const me = ds.currentDatasetId
  return relation.left_dataset_id === me
    ? {
        datasetName: relation.right_dataset_name ?? relation.right_dataset_id,
        fieldLabel: relation.right_field_label ?? relation.right_field_id,
        myFieldLabel: relation.left_field_label ?? relation.left_field_id,
      }
    : {
        datasetName: relation.left_dataset_name ?? relation.left_dataset_id,
        fieldLabel: relation.left_field_label ?? relation.left_field_id,
        myFieldLabel: relation.right_field_label ?? relation.right_field_id,
      }
}

function joinTypeLabel(joinType: RelationJoinType): string {
  return joinType === 'LEFT' ? 'LEFT 以本表为准' : 'INNER 取交集'
}

async function openCreate() {
  const datasetId = ds.currentDatasetId
  if (!datasetId) return
  form.value = { other_dataset_id: '', field_id: '', other_field_id: '', join_type: 'LEFT' }
  otherFields.value = undefined
  try {
    const all = await listDatasets()
    otherDatasets.value = all.filter(
      (d) => d.kind === 'business' && d.dataset_id !== datasetId,
    )
  } catch {
    otherDatasets.value = []
  }
  createVisible.value = true
}

async function onOtherDatasetChange(datasetId: string) {
  form.value.other_field_id = ''
  otherFields.value = undefined
  if (!datasetId) return
  try {
    const detail = await getDataset(datasetId)
    otherFields.value = detail.fields ?? []
  } catch {
    otherFields.value = []
  }
}

async function submitCreate() {
  const datasetId = ds.currentDatasetId
  const f = form.value
  if (!datasetId) return
  if (!f.other_dataset_id || !f.field_id || !f.other_field_id) {
    ElMessage.warning('请完整填写关联双方的字段')
    return
  }
  createSaving.value = true
  try {
    await createRelation(datasetId, {
      left_field_id: f.field_id,
      right_dataset_id: f.other_dataset_id,
      right_field_id: f.other_field_id,
      join_type: f.join_type,
    })
    createVisible.value = false
    ElMessage.success('关联已保存')
    await loadRelations()
  } catch (e) {
    ElMessage.error(e instanceof DataPilotApiError ? e.message : '关联保存失败')
  } finally {
    createSaving.value = false
  }
}

function openEdit(relation: DatasetRelation) {
  editingRelation.value = relation
  editJoinType.value = relation.join_type
  editVisible.value = true
}

async function submitEdit() {
  const datasetId = ds.currentDatasetId
  const relation = editingRelation.value
  if (!datasetId || !relation) return
  try {
    await updateRelation(datasetId, relation.id, editJoinType.value)
    editVisible.value = false
    ElMessage.success('关联已更新')
    await loadRelations()
  } catch (e) {
    ElMessage.error(e instanceof DataPilotApiError ? e.message : '关联更新失败')
  }
}

async function removeRelation(relation: DatasetRelation) {
  const datasetId = ds.currentDatasetId
  if (!datasetId) return
  try {
    await ElMessageBox.confirm(
      '删除该关联后，依赖它的跨数据集提问将改为引导重新声明。历史运行记录保留但不再引用该关联。',
      '删除关联',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  try {
    await deleteRelation(datasetId, relation.id)
    ElMessage.success('关联已删除')
    await loadRelations()
  } catch (e) {
    ElMessage.error(e instanceof DataPilotApiError ? e.message : '关联删除失败')
  }
}

watch(
  [() => props.datasetId, () => ds.currentDatasetId, summary],
  () => { void loadRelations() },
  { immediate: true },
)

// ---- FR-067 从 MySQL 刷新数据（DP-102，BR-107）----
const refreshing = ref(false)

async function onMysqlRefresh() {
  let tableName = ''
  try {
    const res = await ElMessageBox.prompt(
      '将从本地 MySQL 重新拉取同结构数据表（列名与顺序需完全一致），刷新后数据版本 +1，历史执行记录仍引用旧版本。请输入 MySQL 表名：',
      '从 MySQL 刷新数据',
      {
        confirmButtonText: '刷新',
        cancelButtonText: '取消',
        inputPattern: /\S+/,
        inputErrorMessage: '表名不能为空',
      },
    )
    tableName = res.value.trim()
  } catch {
    return // 用户取消
  }
  refreshing.value = true
  try {
    const result = await refreshDatasetFromMysql(props.datasetId, '', tableName)
    ElMessage.success(
      `刷新成功：${result.row_count} 行，数据版本 ${result.data_version}`,
    )
    await ds.selectDataset(props.datasetId)
  } catch (e) {
    const err = e as { message?: string }
    ElMessage.error(err?.message || '刷新失败')
  } finally {
    refreshing.value = false
  }
}
</script>

<template>
  <div v-if="ds.loading" class="loading">加载中...</div>
  <el-empty v-else-if="!ds.currentDetail" description="数据集不存在或无法加载">
    <el-button @click="router.push('/datasets')">返回列表</el-button>
  </el-empty>

  <div v-else class="detail">
    <div class="detail-header">
      <div class="left">
        <el-button link @click="router.push('/datasets')">
          ← 返回数据集列表
        </el-button>
        <h2>{{ ds.currentDetail.name }}</h2>
        <div class="meta">
          <el-tag size="small" :type="isDictionary ? 'info' : (summary?.kind === 'summary' ? 'warning' : 'primary')">
            {{ summary?.kind === 'business' ? '业务数据集' : summary?.kind === 'summary' ? '汇总表' : '数据字典' }}
          </el-tag>
          <!-- DP-123：归属与共享（UX P-02） -->
          <span class="muted">归属：{{ ownerLabel(summary?.owner_username) }}</span>
          <el-tag size="small" :type="visibilityTagType(summary?.visibility)">
            {{ visibilityLabel(summary?.visibility) }}
          </el-tag>
          <span class="muted">
            {{ summary?.row_count }} 行 × {{ summary?.column_count }} 列
            <span v-if="summary?.source?.original_name"> · 来源: {{ summary.source.original_name }}</span>
          </span>
        </div>
        <p v-if="isDictionary" class="note">
          数据字典仅用于查看字段说明，不可用于自然语言分析。
        </p>
        <p v-else-if="summary?.kind === 'summary'" class="note">
          汇总表可独立单表只读分析，不支持与其他表关联。
        </p>
      </div>
      <div class="right">
        <el-button
          v-if="!isDictionary && canManage"
          :loading="refreshing"
          title="从 MySQL 重新拉取同结构表数据（快照，数据版本 +1）"
          @click="onMysqlRefresh"
        >
          从 MySQL 刷新数据
        </el-button>
        <el-button v-if="canManage" @click="openRename">重命名</el-button>
        <el-button v-if="canManage" type="primary" plain @click="openShare">共享设置</el-button>
        <el-button v-if="!isDictionary" type="primary" @click="goAnalyze">开始分析 →</el-button>
      </div>
    </div>

    <el-tabs
      v-if="!isDictionary || ds.currentPreview"
      v-model="activeTab"
      type="border-card"
      @tab-change="onTabChange"
    >
      <el-tab-pane name="data" label="数据预览">
        <div class="preview-note">
          前 {{ ds.currentPreview?.preview_limit ?? 20 }} 行预览。
          <span v-if="ds.currentPreview?.truncated_to_preview_limit" class="muted">
            共 {{ ds.currentPreview?.total_rows_in_source }} 行，仅预览前 20 行。
          </span>
        </div>
        <el-table :data="previewRows" border stripe max-height="420">
          <el-table-column
            v-for="col in previewCols"
            :key="col.index"
            :label="col.name"
            :prop="col.name"
            min-width="120"
            show-overflow-tooltip
          />
        </el-table>
      </el-tab-pane>

      <el-tab-pane v-if="summary?.fields?.length" name="fields" label="字段与质量">
        <p v-if="isDictionary" class="note">
          数据字典仅用于说明/预览，字段类型不可修正。
        </p>
        <el-table :data="summary.fields" border stripe>
          <el-table-column label="序号" prop="ordinal" width="80" />
          <el-table-column label="源字段名" prop="source_name" min-width="160" />
          <el-table-column label="当前类型" width="140">
            <template #default="{ row }">
              <span>{{ typeLabel(row.effective_type) }}</span>
              <el-tag
                v-if="row.type_source === 'manual'"
                size="small"
                type="warning"
                class="manual-tag"
              >已修正</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="推断类型" width="110">
            <template #default="{ row }">
              <span class="muted">{{ typeLabel(row.inferred_type) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="非空数" prop="non_null_count" width="100" />
          <el-table-column label="缺失数" prop="missing_count" width="100" />
          <el-table-column label="示例值" prop="sample_values" min-width="220">
            <template #default="{ row }">
              <span v-if="row.sample_values?.length" class="muted">
                {{ row.sample_values.slice(0, 3).join(' | ') }}
              </span>
            </template>
          </el-table-column>
          <el-table-column v-if="!isDictionary && canManage" label="类型修正" min-width="220">
            <template #default="{ row }">
              <el-select
                v-model="fixTargets[row.id]"
                placeholder="选择目标类型"
                size="small"
                style="width: 110px"
              >
                <el-option
                  v-for="opt in targetOptions"
                  :key="opt.value"
                  :label="opt.label"
                  :value="opt.value"
                />
              </el-select>
              <el-button
                size="small"
                type="primary"
                plain
                style="margin-left: 8px"
                :loading="fixLoadingId === row.id"
                @click="startFix(row)"
              >保存</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <el-tab-pane v-if="supportsRelations" name="relations">
        <template #label>
          关联关系
          <el-tag v-if="relations.length" size="small" type="primary" class="manual-tag">
            {{ relations.length }}
          </el-tag>
        </template>
        <div class="relations-toolbar">
          <p class="note" style="margin: 0">
            声明「哪两列是同一个东西」后，即可跨数据集联合提问。
            仅支持等值关联（LEFT 以本表为准 / INNER 取交集）。
          </p>
          <el-button v-if="canManage" type="primary" plain @click="openCreate">添加关联</el-button>
        </div>
        <el-alert
          v-if="relationError"
          type="error"
          :closable="false"
          :title="relationError"
          show-icon
          style="margin-bottom: 12px"
        >
          <el-button link type="primary" @click="loadRelations">重新加载</el-button>
        </el-alert>
        <el-empty
          v-else-if="!relations.length && !relationLoading"
          description="还没有关联关系。声明'哪两列是同一个东西'后，即可跨数据集提问。"
        />
        <el-table v-else :data="relations" border stripe v-loading="relationLoading">
          <el-table-column label="对侧数据集.字段" min-width="200">
            <template #default="{ row }">
              {{ otherSide(row).datasetName }}.{{ otherSide(row).fieldLabel }}
            </template>
          </el-table-column>
          <el-table-column label="本表字段" min-width="140">
            <template #default="{ row }">{{ otherSide(row).myFieldLabel }}</template>
          </el-table-column>
          <el-table-column label="连接类型" width="150">
            <template #default="{ row }">
              <el-tag size="small" :type="row.join_type === 'LEFT' ? 'primary' : 'warning'">
                {{ joinTypeLabel(row.join_type) }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="创建时间" min-width="180">
            <template #default="{ row }">{{ formatBeijingDateTime(row.created_at) }}</template>
          </el-table-column>
          <el-table-column v-if="canManage" label="操作" width="150">
            <template #default="{ row }">
              <el-button size="small" link type="primary" @click="openEdit(row)">编辑</el-button>
              <el-button size="small" link type="danger" @click="removeRelation(row)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>
    </el-tabs>

    <!-- DP-031 确认对话框：转换说明（受影响指标在保存后提示，Q5-A 不做预检） -->
    <el-dialog v-model="confirmVisible" title="确认修正字段类型" width="520px">
      <p v-if="pendingField">
        将把字段「{{ pendingField.source_name }}」的类型由
        {{ typeLabel(pendingField.effective_type) }} 修正为
        {{ typeLabel(fixTargets[pendingField.id]) }}。
      </p>
      <ul class="fix-notes">
        <li>日期支持 YYYY-M-D、YYYY/M/D、YYYY.M.D（月、日可 1～2 位）、YYYYMMDD、YYYY年M月D日；转换后统一为 YYYY-MM-DD。</li>
        <li>数值会去除合法千分位；货币符号、百分号及无法识别的数字写法不会被猜测转换。</li>
        <li>数据版本 +1，历史分析结果不受影响（仍记录当时的版本）。</li>
        <li>若有值无法转换，本次不会做任何修改，并展示失败行。</li>
        <li>保存后会提示受影响的指标；指标定义不会被自动改动。</li>
      </ul>
      <template #footer>
        <el-button @click="confirmVisible = false">取消</el-button>
        <el-button type="primary" :loading="!!fixLoadingId" @click="applyFix">
          确认修正
        </el-button>
      </template>
    </el-dialog>

    <!-- DP-031 受影响指标提示（BR-024：只提示不改动） -->
    <el-dialog v-model="impactVisible" title="修正已生效" width="560px">
      <p v-if="lastResult">
        字段「{{ lastResult.source_name }}」已修正为
        {{ typeLabel(lastResult.effective_type) }}（数据版本
        {{ lastResult.previous_data_version }} → {{ lastResult.data_version }}，
        转换 {{ lastResult.converted_rows }} 个值）。
      </p>
      <template v-if="impacts.length">
        <p>以下指标引用了该字段，请确认口径（指标定义未被改动）：</p>
        <el-table :data="impacts" border size="small">
          <el-table-column label="指标" prop="name" min-width="140" />
          <el-table-column label="修正后是否合法" width="130">
            <template #default="{ row }">
              <el-tag size="small" :type="row.valid ? 'success' : 'danger'">
                {{ row.valid ? '仍合法' : '不再合法' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="原因" min-width="220">
            <template #default="{ row }">
              <span class="muted">{{ row.reason ?? '—' }}</span>
            </template>
          </el-table-column>
        </el-table>
      </template>
      <p v-else class="muted">没有指标引用该字段，无需处理。</p>
      <template #footer>
        <el-button type="primary" @click="impactVisible = false">知道了</el-button>
      </template>
    </el-dialog>

    <!-- DP-031 转换失败对话框（EX-021：零改动 + 失败行示例） -->
    <el-dialog v-model="failureVisible" title="修正未生效：整列保持原值" width="720px">
      <el-alert
        type="error"
        :closable="false"
        show-icon
        title="只要有一个非空值无法转换，整列都不会修改"
        description="不会跳过错误行，也不会把部分值改成新类型。请按行号修正原文件后重新上传为新数据集。"
        style="margin-bottom: 14px"
      />
      <p>{{ failureInfo?.message ?? '存在无法转换的值，本次未做任何修改。' }}</p>
      <p v-if="failureInfo" class="muted">
        共 {{ failureInfo.total_non_null }} 个非空值，其中
        {{ failureInfo.failed_count }} 个无法转换；以下仅展示接口返回的最多 10 条样本，不是全部失败行：
      </p>
      <el-table :data="failureInfo?.failures ?? []" border size="small">
        <el-table-column label="数据行号" prop="row_no" width="100" />
        <el-table-column label="原始值" prop="value" min-width="140">
          <template #default="{ row }">
            <code>{{ row.value }}</code>
          </template>
        </el-table-column>
        <el-table-column label="失败原因" prop="reason" min-width="220" />
      </el-table>
      <template #footer>
        <el-button @click="exportFailureSamples" :disabled="!failureInfo?.failures?.length">
          导出错误样本 CSV
        </el-button>
        <el-button @click="goReuploadCorrectedFile">修正后重新上传</el-button>
        <el-button type="primary" @click="failureVisible = false">知道了</el-button>
      </template>
    </el-dialog>

    <!-- DP-053 C-06 关联声明弹窗（UX §15.1） -->
    <el-dialog v-model="createVisible" title="添加数据关联" width="560px">
      <el-form label-width="96px">
        <el-form-item label="对侧数据集" required>
          <el-select
            v-model="form.other_dataset_id"
            placeholder="选择要关联的数据集"
            style="width: 100%"
            @change="onOtherDatasetChange"
          >
            <el-option
              v-for="d in otherDatasets"
              :key="d.dataset_id"
              :label="d.name"
              :value="d.dataset_id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="本表字段" required>
          <el-select v-model="form.field_id" placeholder="选择本数据集字段" style="width: 100%">
            <el-option
              v-for="f in currentFields"
              :key="f.id"
              :label="`${f.source_name}（${typeLabel(f.effective_type)}）`"
              :value="f.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="对侧字段" required>
          <el-select
            v-model="form.other_field_id"
            placeholder="选择对侧数据集字段"
            style="width: 100%"
            :disabled="!form.other_dataset_id"
          >
            <el-option
              v-for="f in compatibleOtherFields"
              :key="f.id"
              :label="`${f.source_name}（${typeLabel(f.effective_type)}）`"
              :value="f.id"
            />
          </el-select>
          <div class="muted" style="line-height: 1.6">
            仅显示与本表字段类型兼容的列（数值↔数值、日期↔日期、文本↔文本）。
            <template v-if="form.other_dataset_id && otherFields && !compatibleOtherFields.length">
              对侧数据集没有类型兼容的字段，无法声明关联。
            </template>
          </div>
        </el-form-item>
        <el-form-item label="连接类型">
          <el-radio-group v-model="form.join_type">
            <el-radio value="LEFT">LEFT 以本表为准（关联不上显示为空）</el-radio>
            <el-radio value="INNER">INNER 取交集（只留能关联上的行）</el-radio>
          </el-radio-group>
        </el-form-item>
      </el-form>
      <p class="muted">
        说明：仅支持等值关联；最多 3 份数据集参与一次联合查询。保存后请回到分析页重新提问。
      </p>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="createSaving" @click="submitCreate">保存关联</el-button>
      </template>
    </el-dialog>

    <!-- DP-053 编辑关联（仅连接类型可改） -->
    <el-dialog v-model="editVisible" title="编辑数据关联" width="460px">
      <p v-if="editingRelation" class="muted">
        {{ otherSide(editingRelation).myFieldLabel }} ↔
        {{ otherSide(editingRelation).datasetName }}.{{ otherSide(editingRelation).fieldLabel }}
        （关联双方字段不可修改，如需更换请删除后重建）
      </p>
      <el-radio-group v-model="editJoinType">
        <el-radio value="LEFT">LEFT 以本表为准</el-radio>
        <el-radio value="INNER">INNER 取交集</el-radio>
      </el-radio-group>
      <template #footer>
        <el-button @click="editVisible = false">取消</el-button>
        <el-button type="primary" @click="submitEdit">保存</el-button>
      </template>
    </el-dialog>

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
        <p class="muted">只修改显示名称，不改变内部表、字段、数据版本和历史查询结果。</p>
      </el-form>
      <template #footer>
        <el-button @click="renameVisible = false">取消</el-button>
        <el-button type="primary" :loading="renameSaving" @click="submitRename">保存</el-button>
      </template>
    </el-dialog>

    <!-- DP-123 共享设置切换（UX P-02：私有↔团队共享 + 二次确认） -->
    <el-dialog
      v-model="shareVisible"
      title="共享设置"
      width="480px"
      @close="closeShare"
    >
      <p>当前状态：
        <el-tag size="small" :type="visibilityTagType(summary?.visibility)">
          {{ visibilityLabel(summary?.visibility) }}
        </el-tag>
        <span class="muted">（归属：{{ ownerLabel(summary?.owner_username) }}）</span>
      </p>
      <el-radio-group v-model="shareTarget">
        <el-radio value="private">私有 — 仅你与管理员可见、可分析</el-radio>
        <el-radio value="team">团队共享 — 全员可见、只读（可见≠可改）</el-radio>
      </el-radio-group>
      <p class="muted" style="margin-top: 12px">
        切换后立即生效：团队共享时他人可在列表看到并提问；改回私有后他人将不可见。
        删除、替换、改字段类型、共享设置始终仅 owner 或管理员可操作。
      </p>
      <template #footer>
        <el-button @click="shareVisible = false">取消</el-button>
        <el-button type="primary" :loading="shareSaving" @click="applyShare">确认变更</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.loading { color: #909399; text-align: center; padding: 40px; }
.detail .detail-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  flex-wrap: wrap;
  gap: 16px;
  margin-bottom: 16px;
}
.detail .detail-header .left,
.detail .detail-header .right { min-width: 0; }
.detail .detail-header .left { flex: 1 1 320px; }
.detail .detail-header .right {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 8px;
}
.detail .detail-header .right .el-button { margin-left: 0; }
.detail .detail-header h2 { margin: 4px 0; overflow-wrap: anywhere; }
.meta { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-top: 8px; }
.muted { color: #909399; font-size: 12px; }
.note { margin-top: 8px; font-size: 13px; color: #606266; }
.preview-note { margin-bottom: 8px; color: #606266; font-size: 13px; }
.manual-tag { margin-left: 6px; }
.fix-notes { margin: 8px 0 0 18px; padding: 0; color: #606266; font-size: 13px; }
.fix-notes li { margin-bottom: 4px; }
code { font-family: Consolas, monospace; background: #f5f7fa; padding: 0 4px; }

@media (max-width: 600px) {
  .detail .detail-header .right {
    flex: 1 1 100%;
    justify-content: flex-start;
  }
}
</style>
