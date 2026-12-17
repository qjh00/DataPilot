"""AnalysisIntent：模型只能输出受控的分析意图，不能输出 SQL。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from .common import (
    MAX_DIMENSIONS,
    MAX_FILTERS,
    MAX_LIMIT,
    MAX_ORDER_BY,
    SCHEMA_VERSION,
    STRICT_CONFIG,
)

Aggregation = Literal["sum", "avg", "count", "count_distinct", "min", "max"]
FilterOp = Literal["eq", "ne", "gt", "gte", "lt", "lte", "in", "between"]
TimeUnit = Literal["day", "week", "month", "quarter", "year"]
DateGrain = Literal["week", "month", "quarter"]
TimeAnchor = Literal["dataset_max_date"]
OrderTarget = Literal["measure", "dimension"]
OrderDirection = Literal["asc", "desc"]


class FieldMeasure(BaseModel):
    model_config = STRICT_CONFIG

    kind: Literal["field"]
    field_id: str = Field(min_length=1, max_length=64)
    aggregation: Aggregation


class MetricMeasure(BaseModel):
    model_config = STRICT_CONFIG

    kind: Literal["metric"]
    metric_id: str = Field(min_length=1, max_length=64)


class RowsMeasure(BaseModel):
    model_config = STRICT_CONFIG

    kind: Literal["rows"]


Measure = FieldMeasure | MetricMeasure | RowsMeasure


class FieldRef(BaseModel):
    model_config = STRICT_CONFIG

    field_id: str = Field(min_length=1, max_length=64)
    grain: DateGrain | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class RelativeTimeRange(BaseModel):
    model_config = STRICT_CONFIG

    kind: Literal["relative"]
    field_id: str = Field(min_length=1, max_length=64)
    value: int = Field(ge=1, le=3650)
    unit: TimeUnit
    anchor: TimeAnchor


class AbsoluteTimeRange(BaseModel):
    model_config = STRICT_CONFIG

    kind: Literal["absolute"]
    field_id: str = Field(min_length=1, max_length=64)
    start: str = Field(min_length=1, max_length=32)
    end: str = Field(min_length=1, max_length=32)


TimeRange = RelativeTimeRange | AbsoluteTimeRange


class Filter(BaseModel):
    model_config = STRICT_CONFIG

    field_id: str = Field(min_length=1, max_length=64)
    op: FilterOp
    value: str | list[str] | None = None

    @model_validator(mode="after")
    def _validate_value_shape(self) -> "Filter":
        if self.op in {"in", "between"}:
            if not isinstance(self.value, list) or len(self.value) == 0:
                raise ValueError(f"{self.op} 过滤器需要非空列表值")
        else:
            if self.value is not None and not isinstance(self.value, str):
                raise ValueError(f"{self.op} 过滤器需要标量字符串值")
        return self


class OrderBy(BaseModel):
    model_config = STRICT_CONFIG

    target: OrderTarget
    field_id: str | None = Field(default=None, min_length=1, max_length=64)
    direction: OrderDirection = "asc"

    @model_validator(mode="after")
    def _validate_dimension_target(self) -> "OrderBy":
        if self.target == "dimension" and not self.field_id:
            raise ValueError("dimension 排序必须指定 field_id")
        if self.target == "measure" and self.field_id is not None:
            raise ValueError("measure 排序不能指定 field_id")
        return self


class AnalysisIntent(BaseModel):
    model_config = STRICT_CONFIG

    schema_version: Literal[SCHEMA_VERSION] = SCHEMA_VERSION
    dataset_id: str = Field(min_length=1, max_length=64)
    # V1.2（BR-044/046）：可选字段级扩展，缺省空列表 = 单数据集查询（零回归）
    dataset_refs: list[str] = Field(default_factory=list, max_length=4)
    relation_refs: list[str] = Field(default_factory=list, max_length=3)
    measure: Measure = Field(discriminator="kind")
    dimensions: list[FieldRef] = Field(default_factory=list, max_length=MAX_DIMENSIONS)
    time_range: TimeRange | None = Field(default=None, discriminator="kind")
    filters: list[Filter] = Field(default_factory=list, max_length=MAX_FILTERS)
    order_by: list[OrderBy] = Field(default_factory=list, max_length=MAX_ORDER_BY)
    comparison: None = None
    limit: int | None = Field(default=None, ge=1, le=MAX_LIMIT)
