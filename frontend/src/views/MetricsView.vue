<script setup lang="ts">
import { ref, computed, onMounted, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useDatasetStore } from '../stores/dataset'
import { useAuthStore } from '../stores/auth'
import { getDataset, type DatasetDetail } from '../api/datasets'
import { formatBeijingDateTime } from '../utils/dateTime'
import {
  listMetrics, createMetric, updateMetric, deleteMetric,
  listMetricTemplates, applyMetricTemplate,
  listMetricRevisions, getMetricRevision,
  type MetricResponse, type MetricTemplate, type FieldRole,
  type MetricRevisionItem, type MetricRevisionDetail,
} from '../api/metrics'

const ds = useDatasetStore()
const auth = useAuthStore()
/** viewer 隐藏指标写操作入口（D-UX2，仅体验优化，权限以服务端 403 为准） */
const isViewer = computed(() => auth.user?.role === 'viewer')

onMounted(() => ds.loadDatasets())

const selectedDatasetId = ref<string>('')
const datasetDetail = ref<DatasetDetail | null>(null)
const metrics = ref<MetricResponse[]>([])
const loadingMetrics = ref(false)

// 表单弹窗
const formVisible = ref(false)
const editingMetric = ref<MetricResponse | null>(null)
const formName = ref('')
const formDesc = ref('')
const formFieldId = ref('')
type Aggregation = 'sum' | 'avg' | 'count' | 'count_distinct' | 'min' | 'max'
const formAggregation = ref<Aggregation>('sum')

const datasetFields = computed(() =>
  (datasetDetail.value?.fields ?? []).map(f => ({
    field_id: f.id,
    source_name: f.source_name,
    effective_type: f.effective_type,
    internal_name: f.internal_name,
  })),
)

// 选中数据集后：同时加载 fields 详情 + 指标
watch(selectedDatasetId, async (id) => {
  if (!id) { datasetDetail.value = null; metrics.value = []; return }
  try {
    datasetDetail.value = await getDataset(id)
  } catch (e) {
    ElMessage.error('加载数据集详情失败：' + (e as Error).message)
  }
  await loadMetrics()
})

async function loadMetrics() {
  if (!selectedDatasetId.value) return
  loadingMetrics.value = true
  try {
    metrics.value = await listMetrics(selectedDatasetId.value)
  } catch (e) {
    ElMessage.error('加载指标失败：' + (e as Error).message)
  } finally {
    loadingMetrics.value = false
  }
}

function onFieldChange() {
  if (!availableAggregations.value.includes(formAggregation.value)) {
    formAggregation.value = availableAggregations.value[0] as Aggregation
  }
}

// 聚合类型限制：sum/avg 只对数值字段可用
const availableAggregations = computed(() => {
  const field = datasetFields.value.find(f => f.field_id === formFieldId.value)
  if (!field) return ['sum','avg','count','count_distinct','min','max']
  const isNumeric = ['number','integer','real','numeric','float'].includes(field.effective_type)
  if (isNumeric) return ['sum','avg','count','count_distinct','min','max']
  return ['count','count_distinct','min','max']
})

// ui10-pure-start
type Ui10Field = {
  field_id?: string
  id?: string
  source_name?: string
  effective_type: string
  internal_name?: string
}
type Ui10Definition = {
  version: 'v1' | 'v2'
  numerator?: { field_id: string }
  denominator?: { field_id: string }
}
type Ui10Template = {
  template_id: string
  kind: 'simple' | 'ratio'
  roles: Array<{ role_id: string; expected_type: string; required: boolean }>
}
type Ui10DescriptionInput = {
  oldName: string
  oldFieldId?: string
  oldFieldName: string
  oldAggregation: string
  oldDescription: string | null
  nextName: string
  nextFieldId?: string
  nextFieldName: string
  nextAggregation: string
  requestedDescription: string | null
  descriptionEdited?: boolean
  definitionChanged?: boolean
}

const SAME_FIELD_RATIO_ERROR = '分子和分母不能使用同一字段，请选择两个可区分的字段'
const DESCRIPTION_REVIEW_WARNING = '指标定义已变化，请核对说明'

function fieldTypeMatchesRole(field: Ui10Field, expectedType: string) {
  if (expectedType === 'number') {
    return ['number', 'integer', 'real', 'numeric', 'float'].includes(field.effective_type)
  }
  if (expectedType === 'text') return field.effective_type === 'text'
  if (expectedType === 'date') return ['date', 'datetime'].includes(field.effective_type)
  return false
}

function isSameFieldRatio(definition: Ui10Definition, fields: Ui10Field[] = []) {
  if (!definition || definition.version !== 'v2') return false
  const numeratorId = definition.numerator?.field_id
  const denominatorId = definition.denominator?.field_id
  if (!numeratorId || !denominatorId) return false
  if (numeratorId === denominatorId) return true
  const numerator = fields.find(f => f.field_id === numeratorId)
    || fields.find(f => f.id === numeratorId)
  const denominator = fields.find(f => f.field_id === denominatorId)
    || fields.find(f => f.id === denominatorId)
  const left = String(numerator?.internal_name || '').trim().toLowerCase()
  const right = String(denominator?.internal_name || '').trim().toLowerCase()
  return Boolean(left && right && left === right)
}

function ratioMappingError(
  template: Ui10Template,
  mapping: Record<string, string>,
  fields: Ui10Field[] = [],
) {
  if (!template || template.kind !== 'ratio' || template.roles.length < 2) return ''
  const numeratorId = mapping[template.roles[0].role_id]
  const denominatorId = mapping[template.roles[1].role_id]
  if (!numeratorId || !denominatorId) return ''
  if (isSameFieldRatio({
    version: 'v2',
    numerator: { field_id: numeratorId },
    denominator: { field_id: denominatorId },
  }, fields)) {
    return SAME_FIELD_RATIO_ERROR
  }
  return ''
}

function countRatioAvailability(template: Ui10Template, fields: Ui10Field[] = []) {
  if (!template || !['T-04', 'conversion_rate'].includes(template.template_id)) {
    return { available: true, reason: '', count: 0 }
  }
  const compatible = fields.filter(field => template.roles.some(
    role => role.required && fieldTypeMatchesRole(field, role.expected_type),
  ))
  const uniqueFields = new Map<string, Ui10Field>()
  for (const field of compatible) {
    const id = field.field_id || field.id
    if (!id || uniqueFields.has(id)) continue
    const internalName = String(field.internal_name || '').trim().toLowerCase()
    const key = internalName ? `internal:${internalName}` : `field:${id}`
    if (!uniqueFields.has(key)) uniqueFields.set(key, field)
  }
  const count = uniqueFields.size
  if (count >= 2) return { available: true, reason: '', count }
  return {
    available: false,
    count,
    reason: `计数比值模板需要两个可区分的标识字段；当前仅有 ${count} 个可用字段（或字段指向同一内部列），无法创建`,
  }
}

function v1Description(name: string, fieldName: string, aggregation: string) {
  return `${String(name || '').trim()}：${String(aggregation || '').toUpperCase()}(${fieldName})`
}

function reconcileV1Description(input: Ui10DescriptionInput) {
  const oldFormula = v1Description(input.oldName, input.oldFieldName, input.oldAggregation)
  const nextFormula = v1Description(input.nextName, input.nextFieldName, input.nextAggregation)
  const oldDescription = String(input.oldDescription ?? '').trim()
  const requestedDescription = String(input.requestedDescription ?? '').trim()
  const systemGenerated = !oldDescription || oldDescription === oldFormula
  const requestedIsOldSystemFormula = systemGenerated && requestedDescription === oldFormula
  const definitionChanged = Boolean(input.definitionChanged)
    || input.oldName !== input.nextName
    || input.oldFieldId !== input.nextFieldId
    || input.oldAggregation !== input.nextAggregation
  const changed = definitionChanged
    || input.oldName !== input.nextName
    || input.oldFieldName !== input.nextFieldName
    || input.oldAggregation !== input.nextAggregation

  if (systemGenerated && (!input.descriptionEdited || requestedIsOldSystemFormula)) {
    return { description: nextFormula, warning: '', generated: true }
  }
  if (systemGenerated && input.descriptionEdited && !requestedIsOldSystemFormula) {
    return {
      description: requestedDescription,
      warning: changed && requestedDescription ? DESCRIPTION_REVIEW_WARNING : '',
      generated: false,
    }
  }
  return {
    description: input.descriptionEdited ? requestedDescription : oldDescription,
    warning: changed && (!input.descriptionEdited || Boolean(requestedDescription))
      ? DESCRIPTION_REVIEW_WARNING
      : '',
    generated: false,
  }
}
// ui10-pure-end

const formDescriptionEdited = ref(false)
const formDescriptionWarning = ref('')

function selectedFieldName(fieldId: string) {
  return datasetFields.value.find(f => f.field_id === fieldId)?.source_name ?? fieldId
}

function refreshGeneratedDescription() {
  if (!editingMetric.value) {
    if (formDescriptionEdited.value) return
    formDesc.value = formName.value.trim()
      ? v1Description(formName.value, selectedFieldName(formFieldId.value), formAggregation.value)
      : ''
    return
  }
  const oldDefinition = editingMetric.value.definition
  if (oldDefinition.version !== 'v1') return
  const result = reconcileV1Description({
    oldName: editingMetric.value.name,
    oldFieldId: oldDefinition.field_id,
    oldFieldName: fieldName(oldDefinition.field_id),
    oldAggregation: oldDefinition.aggregation,
    oldDescription: editingMetric.value.description,
    nextName: formName.value.trim(),
    nextFieldId: formFieldId.value,
    nextFieldName: selectedFieldName(formFieldId.value),
    nextAggregation: formAggregation.value,
    requestedDescription: formDesc.value,
    descriptionEdited: formDescriptionEdited.value,
  })
  if (result.generated || !formDescriptionEdited.value) formDesc.value = result.description
  formDescriptionWarning.value = result.warning
}

watch([formName, formFieldId, formAggregation], refreshGeneratedDescription)

function onDescriptionInput() {
  formDescriptionEdited.value = true
  if (editingMetric.value?.definition.version === 'v1') refreshGeneratedDescription()
}

function openNewMetric() {
  editingMetric.value = null
  formName.value = ''
  formDesc.value = ''
  formFieldId.value = datasetFields.value[0]?.field_id ?? ''
  formAggregation.value = availableAggregations.value[0] as Aggregation
  formDescriptionEdited.value = false
  formDescriptionWarning.value = ''
  formVisible.value = true
}

function openEditMetric(m: MetricResponse) {
  editingMetric.value = m
  formName.value = m.name
  formDesc.value = m.description ?? ''
  formDescriptionEdited.value = false
  formDescriptionWarning.value = ''
  if (m.definition.version === 'v1') {
    formFieldId.value = m.definition.field_id
    formAggregation.value = m.definition.aggregation
  }
  formVisible.value = true
}

async function submitMetric() {
  if (!formName.value.trim()) { ElMessage.warning('请填写指标名称'); return }
  if (!selectedDatasetId.value) { ElMessage.warning('请先选择数据集'); return }

  const editingV2 = editingMetric.value?.definition.version === 'v2'
  if (!editingV2 && !formFieldId.value) { ElMessage.warning('请选择字段'); return }

  const body: Record<string, unknown> = {
    name: formName.value.trim(),
    description: formDesc.value.trim() || null,
  }
  // v2（比值）指标编辑只改名称/说明，定义走模板生成（不在 v1 表单里改）
  if (!editingV2) {
    body.definition = {
      version: 'v1' as const,
      field_id: formFieldId.value,
      aggregation: formAggregation.value,
    }
  }
  if (!editingMetric.value && !formDescriptionEdited.value && !formDesc.value.trim()) {
    body.description = v1Description(
      formName.value, selectedFieldName(formFieldId.value), formAggregation.value,
    )
  }
  try {
    let responseWarning = ''
    if (editingMetric.value) {
      const updated = await updateMetric(editingMetric.value.metric_id, body as any)
      responseWarning = (updated as MetricResponse & { description_warning?: string | null })
        .description_warning ?? ''
      ElMessage.success(responseWarning ? '指标已更新，请核对说明' : '指标已更新')
    } else {
      await createMetric(selectedDatasetId.value, body as any)
      ElMessage.success('指标已创建')
    }
    if (responseWarning || formDescriptionWarning.value) {
      ElMessage.warning(responseWarning || formDescriptionWarning.value)
    }
    formVisible.value = false
    await loadMetrics()
  } catch (e: any) {
    ElMessage.error('操作失败：' + (e?.response?.data?.detail ?? e.message))
  }
}

async function removeMetric(m: MetricResponse) {
  try {
    await ElMessageBox.confirm(`确认删除指标 "${m.name}"？`, '提示', { type: 'warning' })
    await deleteMetric(m.metric_id)
    ElMessage.success('已删除')
    await loadMetrics()
  } catch (e: any) {
    if (e !== 'cancel') ElMessage.error('删除失败：' + (e?.message ?? e))
  }
}

function aggLabel(a: string) {
  return {
    sum: '求和（SUM）',
    avg: '平均（AVG）',
    count: '计数（COUNT）',
    count_distinct: '去重计数（COUNT_DISTINCT）',
    min: '最小值（MIN）',
    max: '最大值（MAX）',
  }[a] ?? a
}

function fieldName(id: string) {
  return datasetFields.value.find(f => f.field_id === id)?.source_name ?? id
}

function definitionText(m: MetricResponse): string {
  const d = m.definition
  if (d.version === 'v2') {
    const base = `${d.numerator.aggregation.toUpperCase()}(${fieldName(d.numerator.field_id)}) ÷ ${d.denominator.aggregation.toUpperCase()}(${fieldName(d.denominator.field_id)})`
    return d.scale === 100 ? base + ' × 100%' : base
  }
  return `${d.aggregation.toUpperCase()}(${fieldName(d.field_id)})`
}

function sameFieldRatio(definition: MetricResponse['definition']) {
  return isSameFieldRatio(definition, datasetFields.value)
}

// ---------------------------------------------------------------------------
// DP-072（FR-014）：指标变更历史抽屉（版本列表 + 旧版本快照 + 变更前后对比）
// ---------------------------------------------------------------------------

const historyVisible = ref(false)
const historyLoading = ref(false)
const historyMetric = ref<MetricResponse | null>(null)
const historyItems = ref<MetricRevisionItem[]>([])
const selectedRevision = ref<MetricRevisionDetail | null>(null)
const prevRevision = ref<MetricRevisionDetail | null>(null)
const revisionLoading = ref(false)

async function openHistory(m: MetricResponse) {
  historyMetric.value = m
  historyItems.value = []
  selectedRevision.value = null
  prevRevision.value = null
  historyVisible.value = true
  historyLoading.value = true
  try {
    const res = await listMetricRevisions(m.metric_id)
    historyItems.value = res.items
    if (res.items.length) await viewRevision(res.items[0].revision)
  } catch (e: any) {
    ElMessage.error('加载变更历史失败：' + (e?.response?.data?.detail ?? e.message))
  } finally {
    historyLoading.value = false
  }
}

async function viewRevision(rev: number) {
  const m = historyMetric.value
  if (!m) return
  revisionLoading.value = true
  try {
    selectedRevision.value = await getMetricRevision(m.metric_id, rev)
    prevRevision.value = rev > 1 ? await getMetricRevision(m.metric_id, rev - 1) : null
  } catch (e: any) {
    ElMessage.error('加载版本详情失败：' + (e?.response?.data?.detail ?? e.message))
  } finally {
    revisionLoading.value = false
  }
}

function changeTypeLabel(t: string) {
  return { created: '创建', updated: '修改', deleted: '删除' }[t] ?? t
}

function statusLabel(s: string) {
  return { active: '启用', draft: '草稿', disabled: '停用' }[s] ?? s
}

function snapshotDefText(definition: unknown): string {
  const d = definition as any
  if (!d || typeof d !== 'object') return String(definition ?? '')
  if (d.version === 'v2') {
    const base = `${String(d.numerator?.aggregation ?? '').toUpperCase()}(${fieldName(d.numerator?.field_id)}) ÷ ${String(d.denominator?.aggregation ?? '').toUpperCase()}(${fieldName(d.denominator?.field_id)})`
    return d.scale === 100 ? base + ' × 100%' : base
  }
  return `${String(d.aggregation ?? '').toUpperCase()}(${fieldName(d.field_id)})`
}

function timeFieldLabel(id: string | null) {
  return id ? fieldName(id) : '未绑定'
}

// 变更前后对比：选中版本 vs 上一版本（v1 为创建初始版本，无对比）
interface DiffRow { label: string; before: string; after: string; changed: boolean }

const revisionDiff = computed<DiffRow[]>(() => {
  const cur = selectedRevision.value
  if (!cur) return []
  const rowsOf = (s: NonNullable<MetricRevisionDetail['snapshot']>): Record<string, string> => ({
    名称: s.name,
    说明: s.description ?? '（空）',
    公式: snapshotDefText(s.definition),
    时间字段: timeFieldLabel(s.time_field_id),
    状态: statusLabel(s.status),
  })
  const after = rowsOf(cur.snapshot)
  const before = prevRevision.value ? rowsOf(prevRevision.value.snapshot) : null
  return Object.keys(after).map((label) => ({
    label,
    before: before ? before[label] : '—',
    after: after[label],
    changed: before ? before[label] !== after[label] : true,
  }))
})

// ---------------------------------------------------------------------------
// 从模板创建（FR-013，DP-036）：模板选择 → 角色映射确认 → 创建
// 推荐仅预选、必须人工确认（BR-027）；缺失字段提示、不自动替换（EX-024）
// ---------------------------------------------------------------------------

const templateDialogVisible = ref(false)
const templates = ref<MetricTemplate[]>([])
const templatesLoaded = ref(false)
const selectedTemplate = ref<MetricTemplate | null>(null)
const roleMapping = ref<Record<string, string>>({})
const templateName = ref('')
const templateTimeFieldId = ref('')
const applying = ref(false)

function isNumericType(t: string) {
  return ['number', 'integer', 'real', 'numeric', 'float'].includes(t)
}

function roleCompatibleFields(role: FieldRole) {
  return datasetFields.value.filter(f => {
    if (role.expected_type === 'number') return isNumericType(f.effective_type)
    if (role.expected_type === 'text') return f.effective_type === 'text'
    return f.effective_type === 'date' || f.effective_type === 'datetime'
  })
}

// 与后端 metric_templates.suggest_field_id 同规则：精确命中 2 分 > 包含 1 分
function suggestField(role: FieldRole): string | null {
  if (!role.suggest_keywords.length) return null
  let best: string | null = null
  let bestScore = 0
  for (const f of roleCompatibleFields(role)) {
    let score = 0
    for (const kw of role.suggest_keywords) {
      if (f.source_name === kw) score = Math.max(score, 2)
      else if (f.source_name.includes(kw)) score = Math.max(score, 1)
    }
    if (score > bestScore) { bestScore = score; best = f.field_id }
  }
  return best
}

function templateMissingRoles(t: MetricTemplate): string[] {
  return t.roles.filter(r => r.required && roleCompatibleFields(r).length === 0).map(r => r.label)
}

function templateUnavailableReason(t: MetricTemplate): string {
  const countRatio = countRatioAvailability(t, datasetFields.value)
  if (!countRatio.available && ['T-04', 'conversion_rate'].includes(t.template_id)) {
    return countRatio.reason
  }
  const missing = templateMissingRoles(t)
  if (missing.length) return `缺失字段：${missing.join('、')}`
  return countRatio.reason
}

const selectedCountRatioAvailability = computed(() => {
  if (!selectedTemplate.value) return { available: true, reason: '' }
  return countRatioAvailability(selectedTemplate.value, datasetFields.value)
})

const templateRatioError = computed(() => {
  if (!selectedTemplate.value) return ''
  return ratioMappingError(selectedTemplate.value, roleMapping.value, datasetFields.value)
})

const dateFields = computed(() => datasetFields.value.filter(f => f.effective_type === 'date'))

async function openTemplateDialog() {
  if (!templatesLoaded.value) {
    try {
      templates.value = await listMetricTemplates()
      templatesLoaded.value = true
    } catch (e) {
      ElMessage.error('加载模板失败：' + (e as Error).message)
      return
    }
  }
  selectedTemplate.value = null
  templateDialogVisible.value = true
}

function selectTemplate(t: MetricTemplate) {
  const reason = templateUnavailableReason(t)
  if (reason) {
    ElMessage.warning(`「${t.name}」${reason}`)
    return
  }
  selectedTemplate.value = t
  const mapping: Record<string, string> = {}
  for (const r of t.roles) {
    const sug = suggestField(r)
    if (sug) mapping[r.role_id] = sug  // 推荐只做预选，确认按钮才算生效
  }
  roleMapping.value = mapping
  templateName.value = t.name
  templateTimeFieldId.value = ''
}

const templateFormulaPreview = computed(() => {
  const t = selectedTemplate.value
  if (!t) return ''
  const names = t.roles.map(r => {
    const f = datasetFields.value.find(x => x.field_id === roleMapping.value[r.role_id])
    return f?.source_name ?? `【${r.label}】`
  })
  const agg = (i: number) => t.roles[i].default_aggregation.toUpperCase()
  if (t.kind === 'simple') return `${agg(0)}(${names[0]})`
  const base = `${agg(0)}(${names[0]}) ÷ ${agg(1)}(${names[1]})`
  return t.scale === 100 ? base + ' × 100%' : base
})

async function submitTemplate() {
  const t = selectedTemplate.value
  if (!t || !selectedDatasetId.value) return
  const unavailableReason = templateUnavailableReason(t)
  if (unavailableReason) {
    ElMessage.warning(unavailableReason)
    return
  }
  const missing = t.roles.filter(r => r.required && !roleMapping.value[r.role_id])
  if (missing.length) {
    ElMessage.warning(`请完成字段映射：${missing.map(r => r.label).join('、')}`)
    return
  }
  if (templateRatioError.value) {
    ElMessage.warning(templateRatioError.value)
    return
  }
  applying.value = true
  try {
    const res = await applyMetricTemplate(selectedDatasetId.value, {
      template_id: t.template_id,
      field_mapping: roleMapping.value,
      time_field_id: templateTimeFieldId.value || null,
      name: templateName.value.trim() || null,
    })
    ElMessage.success(`已创建指标「${res.metric.name}」（来自模板 ${t.template_id}）：${res.formula_text}`)
    templateDialogVisible.value = false
    selectedTemplate.value = null
    await loadMetrics()
  } catch (e: any) {
    ElMessage.error('应用失败：' + (e?.response?.data?.detail ?? e.message))
  } finally {
    applying.value = false
  }
}
</script>

<template>
  <div class="metric-page">
    <div class="page-header">
      <div>
        <h2>指标管理</h2>
        <p class="subtitle">为当前数据集定义可复用的业务指标（如"销售金额 = sum(amount)"）</p>
      </div>
      <div class="actions">
        <el-select v-model="selectedDatasetId" placeholder="选择数据集" style="width: 280px" :loading="ds.loading">
          <el-option v-for="d in ds.datasets" :key="d.dataset_id" :label="d.name" :value="d.dataset_id" />
        </el-select>
        <el-button v-if="!isViewer" type="primary" plain :disabled="!selectedDatasetId" @click="openTemplateDialog">从模板创建</el-button>
        <el-button v-if="!isViewer" type="primary" :disabled="!selectedDatasetId" @click="openNewMetric">+ 新建指标</el-button>
        <el-button :disabled="!selectedDatasetId" @click="loadMetrics" :loading="loadingMetrics">刷新</el-button>
      </div>
    </div>

    <!-- 指标列表 -->
    <el-empty v-if="selectedDatasetId && !loadingMetrics && metrics.length === 0" description="当前数据集还没有指标">
      <el-button v-if="!isViewer" type="primary" @click="openTemplateDialog">从模板创建</el-button>
      <el-button v-if="!isViewer" type="primary" plain @click="openNewMetric">新建第一个指标</el-button>
    </el-empty>

    <div v-else-if="selectedDatasetId" class="metric-list">
      <el-card v-for="m in metrics" :key="m.metric_id" class="metric-card" shadow="hover">
        <div class="metric-card-header">
          <h3>{{ m.name }}</h3>
          <div class="metric-actions">
            <el-button size="small" @click="openHistory(m)">变更历史</el-button>
            <el-button v-if="!isViewer" size="small" @click="openEditMetric(m)">编辑</el-button>
            <el-button v-if="!isViewer" size="small" type="danger" plain @click="removeMetric(m)">删除</el-button>
          </div>
        </div>
        <div class="metric-def">
          <el-tag v-if="m.definition.version === 'v2'" type="warning">比值指标</el-tag>
          <template v-else>
            <el-tag type="info">{{ aggLabel(m.definition.aggregation) }}</el-tag>
            <span class="arrow">of</span>
            <el-tag type="primary">{{ fieldName(m.definition.field_id) }}</el-tag>
          </template>
          <span class="formula">{{ definitionText(m) }}</span>
        </div>
        <p v-if="sameFieldRatio(m.definition)" class="metric-definition-warning" role="alert">
          口径待确认：分子与分母使用同一字段，结果可能恒为 100%
        </p>
        <p v-if="m.description" class="metric-desc">{{ m.description }}</p>
        <p class="metric-meta">更新于 {{ formatBeijingDateTime(m.updated_at) }}</p>
      </el-card>
    </div>

    <!-- 新建/编辑表单弹窗 -->
    <el-dialog
      v-model="formVisible"
      class="metric-form-dialog"
      :title="editingMetric ? '编辑指标' : '新建指标'"
      width="640px"
      :close-on-click-modal="false"
    >
      <el-form :model="{ name: formName, desc: formDesc }" label-width="90px">
        <el-form-item label="指标名称">
          <el-input v-model="formName" maxlength="64" show-word-limit placeholder="如：销售金额" />
        </el-form-item>
        <el-form-item label="说明">
          <el-input
            v-model="formDesc"
            type="textarea"
            :rows="4"
            resize="vertical"
            placeholder="可选：口径说明；留空时按名称、字段和聚合生成"
            @input="onDescriptionInput"
          />
          <p v-if="formDescriptionWarning" class="form-warning" role="alert">
            {{ formDescriptionWarning }}
          </p>
        </el-form-item>
        <template v-if="editingMetric?.definition.version === 'v2'">
          <el-form-item label="公式">
            <span class="formula-readonly">{{ definitionText(editingMetric) }}</span>
            <p class="form-hint">比值指标的公式由模板生成，如需调整请删除后重新从模板创建</p>
          </el-form-item>
        </template>
        <template v-else>
          <el-form-item label="目标字段">
            <el-select v-model="formFieldId" style="width: 100%" @change="onFieldChange">
              <el-option v-for="f in datasetFields" :key="f.field_id" :label="`${f.source_name} (${f.effective_type})`" :value="f.field_id" />
            </el-select>
          </el-form-item>
          <el-form-item label="聚合方式">
            <el-select v-model="formAggregation" style="width: 100%">
              <el-option v-for="a in availableAggregations" :key="a" :label="aggLabel(a)" :value="a" />
            </el-select>
          </el-form-item>
        </template>
      </el-form>
      <template #footer>
        <el-button @click="formVisible = false">取消</el-button>
        <el-button type="primary" @click="submitMetric">{{ editingMetric ? '保存' : '创建' }}</el-button>
      </template>
    </el-dialog>

    <!-- 从模板创建弹窗：模板选择 → 字段映射确认 -->
    <el-dialog v-model="templateDialogVisible" class="template-dialog" :title="selectedTemplate ? `从模板创建：${selectedTemplate.name}` : '从模板创建指标'" width="640px" :close-on-click-modal="false">
      <!-- 第一步：模板选择 -->
      <div v-if="!selectedTemplate" class="template-grid">
        <div
          v-for="t in templates"
          :key="t.template_id"
          class="template-card"
          :class="{ disabled: templateUnavailableReason(t).length > 0 }"
          @click="selectTemplate(t)"
        >
          <div class="template-card-header">
            <strong>{{ t.name }}</strong>
            <el-tag size="small" :type="t.kind === 'ratio' ? 'warning' : 'info'">
              {{ t.kind === 'ratio' ? (t.scale === 100 ? '比值 ×100%' : '比值') : '单聚合' }}
            </el-tag>
          </div>
          <p class="template-desc">{{ t.description }}</p>
          <p v-if="templateUnavailableReason(t)" class="template-missing">
            {{ templateUnavailableReason(t) }}
          </p>
        </div>
      </div>

      <!-- 第二步：角色映射确认 -->
      <div v-else>
        <el-form label-width="120px">
          <el-form-item v-for="role in selectedTemplate.roles" :key="role.role_id" :label="role.label">
            <el-select v-model="roleMapping[role.role_id]" style="width: 100%" clearable :placeholder="`选择${role.label}`">
              <el-option
                v-for="f in roleCompatibleFields(role)"
                :key="f.field_id"
                :label="`${f.source_name} (${f.effective_type})${suggestField(role) === f.field_id ? ' · 推荐' : ''}`"
                :value="f.field_id"
              />
            </el-select>
            <p v-if="!suggestField(role)" class="form-hint">
              未找到推荐字段{{ role.suggest_keywords.length ? `（关键词：${role.suggest_keywords.join('、')}）` : '' }}，请按你的业务口径人工确认映射
            </p>
          </el-form-item>
          <el-alert
            v-if="!selectedCountRatioAvailability.available"
            class="template-ratio-error"
            type="warning"
            :closable="false"
            show-icon
            :title="selectedCountRatioAvailability.reason"
          />
          <p
            v-if="templateRatioError"
            class="form-warning template-ratio-error"
            role="alert"
            :title="templateRatioError"
          >
            {{ templateRatioError }}
          </p>
          <el-form-item label="指标名称">
            <el-input v-model="templateName" maxlength="64" show-word-limit />
          </el-form-item>
          <el-form-item label="时间字段（可选）" class="template-time-field">
            <el-select v-model="templateTimeFieldId" style="width: 100%" clearable placeholder="不选则不绑定时间字段">
              <el-option v-for="f in dateFields" :key="f.field_id" :label="f.source_name" :value="f.field_id" />
            </el-select>
          </el-form-item>
          <el-form-item label="公式预览">
            <div class="formula-preview">
              <code class="formula-readonly formula-compact">{{ templateFormulaPreview }}</code>
            </div>
            <p class="form-hint">请确认字段映射：公式会随所选字段和聚合方式变化。创建后可按当前角色权限维护指标。</p>
          </el-form-item>
        </el-form>
      </div>
      <template #footer>
        <el-button v-if="selectedTemplate" @click="selectedTemplate = null">返回</el-button>
        <el-button v-else @click="templateDialogVisible = false">取消</el-button>
        <el-button
          v-if="selectedTemplate"
          type="primary"
          :loading="applying"
          :disabled="Boolean(templateRatioError) || !selectedCountRatioAvailability.available"
          @click="submitTemplate"
        >确认创建</el-button>
      </template>
    </el-dialog>

    <!-- DP-072：指标变更历史抽屉 -->
    <el-drawer v-model="historyVisible" :title="`变更历史：${historyMetric?.name ?? ''}`" size="560px">
      <el-skeleton v-if="historyLoading" :rows="4" animated />
      <template v-else>
        <div class="history-layout">
          <!-- 版本列表 -->
          <div class="history-list">
            <div
              v-for="item in historyItems"
              :key="item.revision"
              class="history-item"
              :class="{ active: selectedRevision?.revision === item.revision }"
              @click="viewRevision(item.revision)"
            >
              <div class="history-item-head">
                <el-tag size="small" :type="item.change_type === 'deleted' ? 'danger' : item.change_type === 'created' ? 'success' : 'warning'">
                  v{{ item.revision }} · {{ changeTypeLabel(item.change_type) }}
                </el-tag>
                <span class="history-time">{{ formatBeijingDateTime(item.effective_at) }}</span>
              </div>
              <p class="history-summary">{{ item.change_summary ?? '—' }}</p>
              <p class="history-operator">变更人：{{ item.operator }}</p>
            </div>
          </div>

          <!-- 选中版本详情 + 变更前后对比 -->
          <div class="history-detail" v-if="selectedRevision" v-loading="revisionLoading">
            <h4>v{{ selectedRevision.revision }} 口径快照（只读）</h4>
            <table class="snapshot-table">
              <tbody>
                <tr><th>名称</th><td>{{ selectedRevision.snapshot.name }}</td></tr>
                <tr><th>说明</th><td>{{ selectedRevision.snapshot.description ?? '（空）' }}</td></tr>
                <tr><th>公式</th><td class="mono">{{ snapshotDefText(selectedRevision.snapshot.definition) }}</td></tr>
                <tr><th>时间字段</th><td>{{ timeFieldLabel(selectedRevision.snapshot.time_field_id) }}</td></tr>
                <tr><th>状态</th><td>{{ statusLabel(selectedRevision.snapshot.status) }}</td></tr>
                <tr><th>生效时间</th><td>{{ formatBeijingDateTime(selectedRevision.effective_at) }}</td></tr>
              </tbody>
            </table>

            <template v-if="prevRevision">
              <h4>变更前后对比（v{{ prevRevision.revision }} → v{{ selectedRevision.revision }}）</h4>
              <table class="diff-table">
                <thead>
                  <tr><th>字段</th><th>变更前</th><th>变更后</th></tr>
                </thead>
                <tbody>
                  <tr v-for="row in revisionDiff" :key="row.label" :class="{ changed: row.changed }">
                    <td>{{ row.label }}</td>
                    <td>{{ row.before }}</td>
                    <td>{{ row.after }}</td>
                  </tr>
                </tbody>
              </table>
              <p class="form-hint">高亮行 = 本次实际变更的字段；快照一经写入不可修改（BR-059）</p>
            </template>
            <p v-else class="form-hint">v1 为创建初始版本，无变更前对比。</p>
          </div>
        </div>
      </template>
    </el-drawer>
  </div>
</template>

<style scoped>
.metric-page { padding: 16px; }
.page-header { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 16px; flex-wrap: wrap; gap: 12px; }
.page-header h2 { margin: 0 0 4px 0; }
.subtitle { color: #888; margin: 0; font-size: 13px; }
.actions { display: flex; gap: 8px; align-items: center; }
.metric-list { display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 12px; }
.metric-card { margin-bottom: 0; }
.metric-card-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; }
.metric-card-header h3 { margin: 0; font-size: 16px; }
.metric-actions { display: flex; gap: 4px; }
.metric-def { display: flex; align-items: center; gap: 6px; margin-bottom: 6px; flex-wrap: wrap; }
.arrow { color: #aaa; font-size: 12px; }
.formula { color: #606266; font-size: 12px; font-family: monospace; }
.formula-readonly { font-family: Consolas, 'SFMono-Regular', monospace; font-size: 15px; font-weight: 700; color: #1d3f73; }
.formula-compact { display: inline-block; max-width: 100%; font-size: 13px; font-weight: 500; line-height: 1.5; overflow-wrap: anywhere; }
.formula-preview { width: 100%; padding: 8px 10px; border: 1px solid #d9e7f8; border-radius: 6px; background: #f4f8fd; overflow-x: auto; box-sizing: border-box; }
.template-time-field :deep(.el-form-item__label) { white-space: nowrap; }
.metric-desc { color: #666; margin: 4px 0 6px 0; font-size: 13px; }
.metric-definition-warning { color: #b88230; background: #fdf6ec; border-left: 3px solid #e6a23c; border-radius: 4px; padding: 7px 9px; margin: 6px 0; font-size: 12px; line-height: 1.5; }
.metric-meta { color: #aaa; margin: 0; font-size: 12px; }
.form-hint { color: #909399; margin: 4px 0 0 0; font-size: 12px; }
.form-warning { color: #b88230; margin: 6px 0 0; font-size: 12px; line-height: 1.5; }
.template-ratio-error { margin: 0 0 12px 120px; }
.metric-form-dialog, .template-dialog { max-width: calc(100vw - 32px); }
.metric-form-dialog :deep(.el-textarea__inner) { min-height: 104px; }
@media (max-width: 680px) {
  .metric-form-dialog, .template-dialog { width: calc(100vw - 24px) !important; }
  .metric-form-dialog :deep(.el-form-item__label),
  .template-dialog :deep(.el-form-item__label) { width: 76px !important; }
  .template-ratio-error { margin-left: 0; }
  .actions, .page-header { width: 100%; }
  .actions :deep(.el-select) { width: 100% !important; }
}
.template-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 12px; }
.template-card { border: 1px solid #dcdfe6; border-radius: 8px; padding: 12px; cursor: pointer; transition: border-color .15s; }
.template-card:hover { border-color: #409eff; }
.template-card.disabled { opacity: .55; cursor: not-allowed; }
.template-card-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; }
.template-desc { color: #666; font-size: 12px; margin: 0; line-height: 1.5; }
.template-missing { color: #e6a23c; font-size: 12px; margin: 6px 0 0 0; }
.history-layout { display: flex; gap: 16px; align-items: flex-start; }
.history-list { flex: 0 0 200px; display: flex; flex-direction: column; gap: 8px; max-height: 60vh; overflow-y: auto; }
.history-item { border: 1px solid #dcdfe6; border-radius: 8px; padding: 8px 10px; cursor: pointer; }
.history-item:hover { border-color: #409eff; }
.history-item.active { border-color: #409eff; background: #ecf5ff; }
.history-item-head { display: flex; justify-content: space-between; align-items: center; gap: 6px; flex-wrap: wrap; }
.history-time { color: #aaa; font-size: 11px; }
.history-summary { margin: 4px 0 2px 0; font-size: 12px; color: #303133; }
.history-operator { margin: 0; font-size: 11px; color: #909399; }
.history-detail { flex: 1; min-width: 0; }
.history-detail h4 { margin: 0 0 8px 0; font-size: 13px; }
.snapshot-table, .diff-table { width: 100%; border-collapse: collapse; font-size: 12px; margin-bottom: 12px; }
.snapshot-table th, .snapshot-table td, .diff-table th, .diff-table td { border: 1px solid #ebeef5; padding: 4px 8px; text-align: left; }
.snapshot-table th { width: 72px; background: #f5f7fa; color: #606266; }
.diff-table tr.changed td { background: #fdf6ec; font-weight: 600; }
.mono { font-family: monospace; }
</style>
