"""DP-012：指标定义校验服务。

纯确定性程序，不访问元数据库（调用方负责把现有数据通过参数传入）。
不接模型输出。不执行 SQL。
"""

from __future__ import annotations

from dataclasses import dataclass

from datapilot.domain.metrics.metric_definition import (
    MetricDefinitionV1,
    MetricDefinitionV2,
    MetricValidationError,
)


# 聚合白名单
_ALLOWED_AGGREGATIONS = frozenset({
    "sum", "avg", "count", "count_distinct", "min", "max",
})

# 需要字段是数值类型的聚合
_NUMERIC_ONLY_AGGS = frozenset({"sum", "avg"})

# 数值推断类型集合（与 query_plan.NUMERIC_TYPES 一致）
_NUMERIC_TYPES = frozenset({"number", "integer", "real", "numeric", "float"})

# 日期推断类型集合
_DATE_TYPES = frozenset({"date", "datetime"})


def validate_for_save(
    *,
    dataset_id: str,
    name: str,
    definition: MetricDefinitionV1 | MetricDefinitionV2,
    time_field_id: str | None,
    existing_fields: list[dict],
    existing_names: set[str],
    allow_unchanged_legacy_ratio: bool = False,
) -> None:
    """校验指标定义，全部合法才返回；任何一条非法抛 MetricValidationError。

    参数
    ----
    dataset_id: str —— 所属数据集（只用于错误消息）
    name: str —— 指标名称
    definition: MetricDefinitionV1 | MetricDefinitionV2 —— 结构化定义（v2 为比值）
    time_field_id: str | None —— 可选时间字段
    existing_fields: list[dict] —— 该数据集所有字段（dict 需含 id 和 effective_type）
    existing_names: set[str] —— 该数据集已存在的指标名称集合
    allow_unchanged_legacy_ratio: bool —— 仅更新名称/说明且未提交新定义时，
        放行历史同字段比值的其他校验；任何新定义仍执行同字段拒绝。
    """

    # 1. 名称校验
    _validate_name(name, existing_names)

    # 2. definition_json 已经由 Pydantic 严格模式校验版本、field_id、aggregation 格式

    # 3. field_id 存在性 + aggregation 类型匹配（v2 比值：分子/分母各走一遍，DP-034）
    if isinstance(definition, MetricDefinitionV2):
        refs: list[_FieldRef] = []
        for label, part in (("分子", definition.numerator), ("分母", definition.denominator)):
            try:
                field = _validate_field_exists(part.field_id, existing_fields)
                _validate_aggregation_type(part.aggregation, field.effective_type, part.field_id)
                refs.append(field)
            except MetricValidationError as exc:
                raise MetricValidationError(f"{label}校验失败：{exc}") from exc
        if not allow_unchanged_legacy_ratio and _ratio_uses_same_field(refs[0], refs[1]):
            raise MetricValidationError("分子和分母不能使用同一字段，请选择两个可区分的字段")
    else:
        field = _validate_field_exists(definition.field_id, existing_fields)
        _validate_aggregation_type(definition.aggregation, field.effective_type, definition.field_id)

    # 4. time_field_id（可选）
    if time_field_id is not None:
        _validate_time_field(time_field_id, existing_fields)

    return None


# ---------------------------------------------------------------------------
# 内部校验函数（逐个抛，遇到第一个就停）
# ---------------------------------------------------------------------------

def _validate_name(name: str, existing_names: set[str]) -> None:
    stripped = name.strip()
    if not stripped:
        raise MetricValidationError("指标名称不能为空")
    if len(stripped) > 64:
        raise MetricValidationError(
            f"指标名称过长（{len(stripped)} 字符），最多 64 字符"
        )
    if stripped in existing_names:
        raise MetricValidationError(
            f"指标名称已存在: {stripped!r}（同一数据集内指标名称不可重复）"
        )


def _validate_field_exists(field_id: str, existing_fields: list[dict]):
    for f in existing_fields:
        if f["id"] == field_id:
            return _FieldRef(
                field_id=field_id,
                effective_type=f["effective_type"],
                internal_name=f.get("internal_name"),
            )
    raise MetricValidationError(
        f"definition.field_id {field_id!r} 在当前数据集字段中不存在"
    )


def _ratio_uses_same_field(numerator: "_FieldRef", denominator: "_FieldRef") -> bool:
    if numerator.field_id == denominator.field_id:
        return True
    # 不同 field_id 正常不会指向同一内部列；历史/手工数据出现该情况时同样拒绝。
    left = (numerator.internal_name or "").strip().lower()
    right = (denominator.internal_name or "").strip().lower()
    return bool(left and right and left == right)


def _validate_aggregation_type(
    aggregation: str, effective_type: str, field_id: str
) -> None:
    if aggregation not in _ALLOWED_AGGREGATIONS:
        raise MetricValidationError(
            f"不支持的聚合方式: {aggregation!r}（只支持 sum/avg/count/count_distinct/min/max）"
        )
    if aggregation in _NUMERIC_ONLY_AGGS and effective_type not in _NUMERIC_TYPES:
        raise MetricValidationError(
            f"聚合 {aggregation!r} 要求数值类型字段，"
            f"field_id={field_id!r} 的当前生效类型是 {effective_type!r}（文本/日期字段不能求和/求平均）"
        )


def _validate_time_field(time_field_id: str, existing_fields: list[dict]) -> None:
    for f in existing_fields:
        if f["id"] == time_field_id:
            if f["effective_type"] not in _DATE_TYPES:
                raise MetricValidationError(
                    f"time_field_id {time_field_id!r} 的当前生效类型是 {f['effective_type']!r}，"
                    f"必须是 date 类型"
                )
            return
    raise MetricValidationError(
        f"time_field_id {time_field_id!r} 在当前数据集字段中不存在"
    )


@dataclass
class _FieldRef:
    field_id: str
    effective_type: str
    internal_name: str | None = None
