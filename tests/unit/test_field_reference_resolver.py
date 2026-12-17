"""P4（DP-092）：字段引用名称→field_id 确定性解析器测试（TDD 先红后绿）。

背景：field_id 是 uuid4().hex（32 位随机串），模型抄写 UUID 会随机选错条目
（实测「按 channel_code 分组」两次被解析为 category_code 的 UUID）。
方案 A（DEC-20261210-73）：模型填字段名称，程序确定性翻译成 field_id。
"""
from __future__ import annotations

import pytest

from datapilot.domain.catalog import CatalogField, CatalogMetric, DatasetCatalog
from datapilot.domain.schemas import SemanticValidationError
from datapilot.domain.schemas.analysis_intent import (
    AnalysisIntent,
    FieldMeasure,
    FieldRef,
    Filter,
    OrderBy,
    RelativeTimeRange,
)
from datapilot.domain.schemas.field_reference import (
    resolve_intent_refs,
    resolve_output_refs,
)
from datapilot.domain.schemas.model_output import ModelOutput


def _primary() -> DatasetCatalog:
    return DatasetCatalog(
        dataset_id="ds_orders",
        fields=(
            CatalogField("f-uuid-1", "order_id", "text"),
            CatalogField("f-uuid-2", "channel_code", "category"),
            CatalogField("f-uuid-3", "category_code", "category"),
            CatalogField("f-uuid-4", "amount", "number"),
            CatalogField("f-uuid-5", "order_date", "date"),
        ),
        metrics=(),
    )


def _extras() -> tuple[DatasetCatalog, ...]:
    return (
        DatasetCatalog(
            dataset_id="ds_ads",
            fields=(
                CatalogField("f-uuid-ads-1", "order_id", "text"),
                CatalogField("f-uuid-ads-2", "ads_cost", "number"),
            ),
            metrics=(),
        ),
    )


def _intent(**overrides) -> AnalysisIntent:
    base = dict(
        dataset_id="ds_orders",
        measure=FieldMeasure(kind="field", field_id="amount", aggregation="sum"),
        dimensions=[FieldRef(field_id="channel_code")],
        filters=[Filter(field_id="channel_code", op="eq", value="天猫")],
    )
    base.update(overrides)
    return AnalysisIntent(**base)


def test_resolves_field_name_to_uuid():
    resolved = resolve_intent_refs(_intent(), _primary())
    assert resolved.measure.field_id == "f-uuid-4"
    assert resolved.dimensions[0].field_id == "f-uuid-2"
    assert resolved.filters[0].field_id == "f-uuid-2"


def test_valid_field_id_passthrough_unchanged():
    resolved = resolve_intent_refs(
        _intent(measure=FieldMeasure(kind="field", field_id="f-uuid-4", aggregation="sum")),
        _primary(),
    )
    assert resolved.measure.field_id == "f-uuid-4"


def test_inherited_uuid_and_new_name_mix():
    """多轮继承的 UUID 直通 + 本轮新过滤用名称，两者共存。"""
    resolved = resolve_intent_refs(
        _intent(
            measure=FieldMeasure(kind="field", field_id="f-uuid-4", aggregation="sum"),
            filters=[Filter(field_id="channel_code", op="eq", value="天猫")],
        ),
        _primary(),
    )
    assert resolved.measure.field_id == "f-uuid-4"
    assert resolved.filters[0].field_id == "f-uuid-2"


def test_time_range_and_order_by_resolved():
    intent = _intent(
        time_range=RelativeTimeRange(
            kind="relative",
            field_id="order_date",
            value=30,
            unit="day",
            anchor="dataset_max_date",
        ),
        order_by=[OrderBy(target="dimension", field_id="channel_code", direction="desc")],
    )
    resolved = resolve_intent_refs(intent, _primary())
    assert resolved.time_range.field_id == "f-uuid-5"
    assert resolved.order_by[0].field_id == "f-uuid-2"


def test_qualified_name_resolves_cross_dataset_duplicate():
    """跨数据集同名字段 order_id：带 dataset_id 前缀精确定位。"""
    intent = _intent(
        dimensions=[FieldRef(field_id="ds_ads.order_id"), FieldRef(field_id="ads_cost")],
    )
    resolved = resolve_intent_refs(intent, _primary(), _extras())
    assert resolved.dimensions[0].field_id == "f-uuid-ads-1"
    assert resolved.dimensions[1].field_id == "f-uuid-ads-2"


def test_qualified_name_resolves_primary_dataset():
    """限定到主数据集的引用（ds_orders.order_id）必须解析成功。

    回归用例（DP-093 X-001/X-003/X-006 根因）：v13 提示词规定同名跨数据集用
    <dataset_id>.<name> 限定，模型对主数据集字段也输出 ds_orders.order_id，
    解析器曾把主数据集字段 dataset_id 标注为 None 导致限定匹配永不命中
    （报"限定字段引用无法解析"），修复后主数据集限定引用应精确命中。
    """
    intent = _intent(
        dimensions=[FieldRef(field_id="ds_orders.order_id"), FieldRef(field_id="ds_ads.order_id")],
    )
    resolved = resolve_intent_refs(intent, _primary(), _extras())
    assert resolved.dimensions[0].field_id == "f-uuid-1"
    assert resolved.dimensions[1].field_id == "f-uuid-ads-1"


def test_qualified_name_primary_and_measure_mixed():
    """限定引用与名称直混（X-003 实测输出形态）：measure 用名称、dims 用限定。"""
    output = ModelOutput(
        schema_version="1.0",
        outcome="analysis",
        analysis=_intent(
            measure=FieldMeasure(kind="field", field_id="ads_cost", aggregation="sum"),
            dimensions=[FieldRef(field_id="ds_orders.order_id"), FieldRef(field_id="ads_cost")],
        ),
    )
    resolved = resolve_output_refs(output, _primary(), _extras())
    assert resolved.analysis.measure.field_id == "f-uuid-ads-2"
    assert resolved.analysis.dimensions[0].field_id == "f-uuid-1"
    assert resolved.analysis.dimensions[1].field_id == "f-uuid-ads-2"


def test_ambiguous_name_prefers_primary_dataset():
    """同名字段无前缀时优先主数据集（X-003 口径：订单明细=主表 order_id）。"""
    intent = _intent(dimensions=[FieldRef(field_id="order_id")])
    resolved = resolve_intent_refs(intent, _primary(), _extras())
    assert resolved.dimensions[0].field_id == "f-uuid-1"


def test_ambiguous_name_across_extras_only_raises():
    extras = (
        DatasetCatalog(
            dataset_id="ds_a",
            fields=(CatalogField("a1", "order_id", "text"),),
            metrics=(),
        ),
        DatasetCatalog(
            dataset_id="ds_b",
            fields=(CatalogField("b1", "order_id", "text"),),
            metrics=(),
        ),
    )
    intent = _intent(dimensions=[FieldRef(field_id="order_id")])
    with pytest.raises(SemanticValidationError):
        resolve_intent_refs(intent, DatasetCatalog(dataset_id="ds_x", fields=(), metrics=()), extras)


def test_unknown_reference_raises():
    with pytest.raises(SemanticValidationError):
        resolve_intent_refs(
            _intent(measure=FieldMeasure(kind="field", field_id="not_a_field", aggregation="sum")),
            _primary(),
        )


def test_metric_name_resolved():
    catalog = DatasetCatalog(
        dataset_id="ds_orders",
        fields=_primary().fields,
        metrics=(CatalogMetric("m-uuid-1", "客单价"),),
    )
    intent = AnalysisIntent(
        dataset_id="ds_orders",
        measure={"kind": "metric", "metric_id": "客单价"},
    )
    resolved = resolve_intent_refs(intent, catalog)
    assert resolved.measure.metric_id == "m-uuid-1"


def test_resolve_output_refs_wraps_model_output():
    output = ModelOutput(
        schema_version="1.0",
        outcome="analysis",
        analysis=_intent(),
    )
    resolved = resolve_output_refs(output, _primary())
    assert resolved.analysis.measure.field_id == "f-uuid-4"


def test_resolve_output_refs_passthrough_non_analysis():
    output = ModelOutput(
        schema_version="1.0",
        outcome="refusal",
        refusal={"reason_code": "OUT_OF_SCOPE", "message": "不支持"},
    )
    assert resolve_output_refs(output, _primary()) is output
