"""把 ModelOutput 与数据集目录做语义对齐：ID 必须来自目录、数据集不能切换。"""

from __future__ import annotations

from datapilot.domain.catalog import DatasetCatalog, QueryScope

from .analysis_intent import AnalysisIntent
from .model_output import ModelOutput


class SemanticValidationError(ValueError):
    """模型输出结构合法，但与当前数据集目录语义不一致。"""


def validate_against_catalog(
    output: ModelOutput, catalog: DatasetCatalog
) -> None:
    if output.outcome != "analysis" or output.analysis is None:
        return
    _validate_intent(output.analysis, catalog)


def validate_intent(intent: AnalysisIntent, catalog: DatasetCatalog) -> None:
    """直接校验 AnalysisIntent 与 catalog 的语义一致性（多轮合并后调用）。"""
    _validate_intent(intent, catalog)


def validate_intent_scope(intent: AnalysisIntent, scope: QueryScope) -> None:
    """V1.2（BR-044/046）：范围与关联引用校验，编译前拒绝。

    - intent.dataset_id 与 dataset_refs 必须 ⊆ 会话范围；
    - relation_refs 必须 ∈ 范围内已声明关联，且关联两端都在范围内；
    - 单数据集意图（两字段为空）行为与既往完全一致。
    """
    if intent.dataset_id not in scope.dataset_ids:
        raise SemanticValidationError(
            f"dataset_id 超出数据范围: {intent.dataset_id!r}"
        )
    for dataset_ref in intent.dataset_refs:
        if dataset_ref not in scope.dataset_ids:
            raise SemanticValidationError(
                f"dataset_refs 引用范围外数据集: {dataset_ref!r}"
            )
    known = {relation.id: relation for relation in scope.relations}
    for relation_ref in intent.relation_refs:
        relation = known.get(relation_ref)
        if relation is None:
            raise SemanticValidationError(
                f"relation_refs 引用未声明关联: {relation_ref!r}"
            )
        if not relation.endpoints() <= scope.dataset_ids:
            raise SemanticValidationError(
                f"关联两端数据集超出数据范围: {relation_ref!r}"
            )


def _validate_intent(intent: AnalysisIntent, catalog: DatasetCatalog) -> None:
    if intent.dataset_id != catalog.dataset_id:
        raise SemanticValidationError(
            f"dataset_id 不匹配: 模型={intent.dataset_id!r} 当前={catalog.dataset_id!r}"
        )

    field_ids = catalog.field_ids()
    metric_ids = catalog.metric_ids()

    measure = intent.measure
    if measure.kind == "field" and measure.field_id not in field_ids:
        raise SemanticValidationError(f"未知 field_id: {measure.field_id!r}")
    if measure.kind == "metric" and measure.metric_id not in metric_ids:
        raise SemanticValidationError(f"未知 metric_id: {measure.metric_id!r}")

    for dimension in intent.dimensions:
        if dimension.field_id not in field_ids:
            raise SemanticValidationError(
                f"维度引用未知 field_id: {dimension.field_id!r}"
            )

    if intent.time_range is not None:
        if intent.time_range.field_id not in field_ids:
            raise SemanticValidationError(
                f"时间范围引用未知 field_id: {intent.time_range.field_id!r}"
            )

    for flt in intent.filters:
        if flt.field_id not in field_ids:
            raise SemanticValidationError(
                f"过滤器引用未知 field_id: {flt.field_id!r}"
            )

    for order in intent.order_by:
        if order.target == "dimension" and order.field_id not in field_ids:
            raise SemanticValidationError(
                f"排序引用未知 field_id: {order.field_id!r}"
            )

    # DP-135：grain 是日期维度的分组粒度，不是 time_range 的过滤单位。
    grained = [dimension for dimension in intent.dimensions if dimension.grain]
    if not grained:
        return

    fields_by_id = {field.field_id: field for field in catalog.fields}
    for dimension in grained:
        if fields_by_id[dimension.field_id].effective_type != "date":
            raise SemanticValidationError("时间趋势的 grain 只能用于 date 类型字段")

    if len(grained) != 1 or len(intent.dimensions) != 1:
        raise SemanticValidationError("趋势只允许一个时间周期维度，不支持额外普通维度")
    if intent.measure.kind == "rows":
        raise SemanticValidationError("rows 明细不能按时间 grain 聚合")
    if intent.comparison is not None:
        raise SemanticValidationError("时间趋势暂不支持 comparison 同比/环比结构")
    if intent.order_by:
        raise SemanticValidationError("趋势固定按时间周期升序，不支持显式 order_by")
    if intent.limit is not None:
        raise SemanticValidationError("完整趋势不支持 limit，系统最多返回 500 个周期")
