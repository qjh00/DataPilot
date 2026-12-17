"""DP-012：结构化指标领域模型。

MVP 轻量版：v1 支持「对单个原始字段 + 单一聚合」的结构化指标。
DP-033（V0.4 预置指标模板）新增 v2：仅支持「单聚合分子 ÷ 单聚合分母」比值形态（可选 ×100）。
复杂公式（A-B、CASE WHEN、窗口函数）仍不做。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, ValidationError, model_validator


class MetricStatus(StrEnum):
    ACTIVE = "active"  # 可用于查询
    DRAFT = "draft"    # 草稿，暂不用于查询
    DISABLED = "disabled"  # 已停用


# ---------------------------------------------------------------------------
# JSON schema for metrics.definition_json
# ---------------------------------------------------------------------------

Aggregation = Literal["sum", "avg", "count", "count_distinct", "min", "max"]


class MetricDefinitionV1(BaseModel):
    """definition_json 的严格 schema（MVP v1）。"""

    model_config = dict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    version: Literal["v1"] = "v1"
    field_id: str = Field(min_length=1, max_length=64)
    aggregation: Aggregation


# ---------------------------------------------------------------------------
# JSON schema for metrics.definition_json（v2 比值定义，DP-033）
# ---------------------------------------------------------------------------

# v2 比值分子/分母允许的聚合（BR-028：min/max 比值无业务意义，排除）
RatioAggregation = Literal["sum", "avg", "count", "count_distinct"]


class RatioPart(BaseModel):
    """比值指标的分子或分母：单个字段 + 单一聚合。"""

    model_config = dict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    field_id: str = Field(min_length=1, max_length=64)
    aggregation: RatioAggregation


class MetricDefinitionV2(BaseModel):
    """definition_json 的严格 schema（v2）：分子 ÷ 分母（可选 ×100）。

    BR-028：只支持这一种多段形态；不做条件聚合、不做加减混合公式。
    """

    model_config = dict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    version: Literal["v2"] = "v2"
    kind: Literal["ratio"] = "ratio"
    scale: Literal[1, 100] = 1
    numerator: RatioPart
    denominator: RatioPart


# ---------------------------------------------------------------------------
# 受控异常
# ---------------------------------------------------------------------------

class MetricValidationError(ValueError):
    """指标定义校验失败（受控，带可读消息）。"""


# ---------------------------------------------------------------------------
# 不可变领域对象
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class MetricDefinition:
    """领域层不可变指标定义（与 metrics 表行一一对应）。"""

    metric_id: str
    dataset_id: str
    name: str
    description: str | None
    definition_json: str  # 存储的 JSON 字符串（MetricDefinitionV1 序列化）
    field_id: str         # 从 definition_json 解出的便捷字段
    aggregation: str      # 同上
    time_field_id: str | None
    status: str           # MetricStatus value
    created_at: str
    updated_at: str


# ---------------------------------------------------------------------------
# definition_json 判别加载（DP-033）
# ---------------------------------------------------------------------------

def parse_definition(raw: str | dict) -> MetricDefinitionV1 | MetricDefinitionV2:
    """按 version 键判别解析 definition_json（字符串或 dict 均可）。

    未知/缺失 version 一律拒绝（宁可拒绝不猜测），抛 MetricValidationError。
    """
    if isinstance(raw, str):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise MetricValidationError(f"definition_json 不是合法 JSON: {exc}") from exc
    elif isinstance(raw, dict):
        data = raw
    else:
        raise MetricValidationError(f"definition_json 类型不支持: {type(raw).__name__}")

    if not isinstance(data, dict):
        raise MetricValidationError("definition_json 必须是 JSON 对象")

    version = data.get("version")
    try:
        if version == "v1":
            return MetricDefinitionV1.model_validate(data)
        if version == "v2":
            return MetricDefinitionV2.model_validate(data)
    except ValidationError as exc:
        raise MetricValidationError(f"definition_json（{version}）校验失败: {exc}") from exc

    raise MetricValidationError(f"未知 definition version: {version!r}")
