"""P4（DP-092）：字段引用名称→field_id 确定性解析（DEC-20261210-73 方案 A）。

背景：field_id 是 uuid4().hex（32 位随机串），模型直接抄写 UUID 会随机选错
目录条目（实测「按 channel_code 分组」两次引用成 category_code 的 UUID）。

规则（确定性程序，不靠提示词自觉）：
1. 引用命中已有 field_id → 原样直通（兼容多轮继承上下文里的 UUID）；
2. 形如 "<dataset_id>.<name>" 的限定引用 → 在对应数据集内按名称精确翻译；
3. 未加限定的名称 → 精确匹配字段名；主数据集唯一命中优先，
   主数据集无命中且扩展数据集唯一命中时取扩展数据集；
4. 其余情况（未知/歧义）→ SemanticValidationError，走既有修复重试链路。

metric 引用同理：metric_id 命中直通，否则按指标名称唯一翻译。
"""

from __future__ import annotations

from datapilot.domain.catalog import CatalogField, DatasetCatalog

from .analysis_intent import AnalysisIntent
from .catalog_validation import SemanticValidationError
from .model_output import ModelOutput


def _resolve_field_ref(
    ref: str,
    primary: DatasetCatalog,
    extras: tuple[DatasetCatalog, ...],
) -> str:
    # DP-093 回归根因修复（DEC-20261210-78）：主数据集字段标注真实 dataset_id，
    # 使 ds_orders.order_id 类限定引用命中主数据集（此前标注 None 永不命中）
    all_fields: list[tuple[str | None, CatalogField]] = [
        (primary.dataset_id, f) for f in primary.fields
    ] + [(c.dataset_id, f) for c in extras for f in c.fields]

    by_id = {f.field_id: f for _, f in all_fields}
    if ref in by_id:
        return ref

    if "." in ref:
        ds_id, name = ref.split(".", 1)
        matches = [
            f
            for f_ds, f in all_fields
            if f.name == name and f_ds == ds_id
        ]
        if len(matches) == 1:
            return matches[0].field_id
        raise SemanticValidationError(
            f"限定字段引用无法解析: {ref!r}"
        )

    primary_matches = [f for f in primary.fields if f.name == ref]
    if len(primary_matches) == 1:
        return primary_matches[0].field_id
    extra_matches = [
        f for c in extras for f in c.fields if f.name == ref
    ]
    if not primary_matches and len(extra_matches) == 1:
        return extra_matches[0].field_id
    if primary_matches or extra_matches:
        raise SemanticValidationError(
            f"字段名称存在歧义（多个数据集同名）: {ref!r}，请用 <dataset_id>.<名称> 限定"
        )
    raise SemanticValidationError(f"未知字段引用: {ref!r}")


def _resolve_metric_ref(ref: str, catalog: DatasetCatalog) -> str:
    metrics = catalog.metrics or ()
    if any(m.metric_id == ref for m in metrics):
        return ref
    matches = [m for m in metrics if m.name == ref]
    if len(matches) == 1:
        return matches[0].metric_id
    if matches:
        raise SemanticValidationError(f"指标名称存在歧义: {ref!r}")
    raise SemanticValidationError(f"未知指标引用: {ref!r}")


def resolve_intent_refs(
    intent: AnalysisIntent,
    primary: DatasetCatalog,
    extras: tuple[DatasetCatalog, ...] = (),
) -> AnalysisIntent:
    """把 intent 内所有字段/指标引用解析为目录 ID，返回新 intent（不改原对象）。"""

    def field(ref: str) -> str:
        return _resolve_field_ref(ref, primary, extras)

    measure = intent.measure
    if measure.kind == "field":
        measure = measure.model_copy(update={"field_id": field(measure.field_id)})
    elif measure.kind == "metric":
        measure = measure.model_copy(
            update={"metric_id": _resolve_metric_ref(measure.metric_id, primary)}
        )

    return intent.model_copy(
        update={
            "measure": measure,
            "dimensions": [
                d.model_copy(update={"field_id": field(d.field_id)})
                for d in intent.dimensions
            ],
            "time_range": (
                intent.time_range.model_copy(
                    update={"field_id": field(intent.time_range.field_id)}
                )
                if intent.time_range is not None
                else None
            ),
            "filters": [
                f.model_copy(update={"field_id": field(f.field_id)})
                for f in intent.filters
            ],
            "order_by": [
                (
                    o.model_copy(update={"field_id": field(o.field_id)})
                    if o.field_id is not None
                    else o
                )
                for o in intent.order_by
            ],
        }
    )


def resolve_output_refs(
    output: ModelOutput,
    primary: DatasetCatalog,
    extras: tuple[DatasetCatalog, ...] = (),
) -> ModelOutput:
    """非 analysis 输出原样返回；analysis 输出做字段引用解析后返回新对象。"""
    if output.outcome != "analysis" or output.analysis is None:
        return output
    resolved = resolve_intent_refs(output.analysis, primary, extras)
    return output.model_copy(update={"analysis": resolved})
