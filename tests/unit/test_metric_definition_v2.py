"""DP-033 领域层测试：MetricDefinitionV2（比值指标定义）与判别加载。

纯领域测试，不连接数据库、不调模型。
TDD：先红后绿（本文件先于实现创建）。
"""

import json

import pytest
from pydantic import ValidationError

from datapilot.domain.metrics.metric_definition import (
    MetricDefinitionV1,
    MetricDefinitionV2,
    MetricValidationError,
    RatioPart,
    parse_definition,
)


# ---------------------------------------------------------------------------
# MetricDefinitionV2 严格模式
# ---------------------------------------------------------------------------

class TestMetricDefinitionV2:
    def test_valid_scale_1(self):
        d = MetricDefinitionV2(
            numerator=RatioPart(field_id="f_amount", aggregation="sum"),
            denominator=RatioPart(field_id="f_order", aggregation="count_distinct"),
        )
        assert d.version == "v2"
        assert d.kind == "ratio"
        assert d.scale == 1

    def test_valid_scale_100(self):
        d = MetricDefinitionV2(
            scale=100,
            numerator=RatioPart(field_id="f_refund", aggregation="sum"),
            denominator=RatioPart(field_id="f_qty", aggregation="sum"),
        )
        assert d.scale == 100

    @pytest.mark.parametrize("bad_scale", [0, 50, 2, -1, 1000])
    def test_scale_whitelist(self, bad_scale):
        with pytest.raises(ValidationError):
            MetricDefinitionV2(
                scale=bad_scale,
                numerator=RatioPart(field_id="f_a", aggregation="sum"),
                denominator=RatioPart(field_id="f_b", aggregation="sum"),
            )

    @pytest.mark.parametrize("bad_agg", ["min", "max", "median", "", "SUM"])
    def test_part_aggregation_whitelist(self, bad_agg):
        with pytest.raises(ValidationError):
            RatioPart(field_id="f_a", aggregation=bad_agg)

    @pytest.mark.parametrize("good_agg", ["sum", "avg", "count", "count_distinct"])
    def test_part_aggregation_allowed(self, good_agg):
        p = RatioPart(field_id="f_a", aggregation=good_agg)
        assert p.aggregation == good_agg

    def test_field_id_empty_rejected(self):
        with pytest.raises(ValidationError):
            RatioPart(field_id="", aggregation="sum")

    def test_field_id_too_long_rejected(self):
        with pytest.raises(ValidationError):
            RatioPart(field_id="x" * 65, aggregation="sum")

    def test_extra_key_rejected(self):
        with pytest.raises(ValidationError):
            MetricDefinitionV2(
                version="v2",
                kind="ratio",
                scale=1,
                numerator=RatioPart(field_id="f_a", aggregation="sum"),
                denominator=RatioPart(field_id="f_b", aggregation="sum"),
                evil="DROP TABLE",
            )

    def test_kind_must_be_ratio(self):
        with pytest.raises(ValidationError):
            MetricDefinitionV2(
                version="v2",
                kind="derived",
                numerator=RatioPart(field_id="f_a", aggregation="sum"),
                denominator=RatioPart(field_id="f_b", aggregation="sum"),
            )


# ---------------------------------------------------------------------------
# parse_definition：v1/v2 判别加载
# ---------------------------------------------------------------------------

class TestParseDefinition:
    def test_v1_dict_round_trip(self):
        v1 = MetricDefinitionV1(field_id="f_amount", aggregation="sum")
        parsed = parse_definition(v1.model_dump())
        assert isinstance(parsed, MetricDefinitionV1)
        assert parsed.field_id == "f_amount"
        assert parsed.aggregation == "sum"

    def test_v2_dict_round_trip(self):
        v2 = MetricDefinitionV2(
            scale=100,
            numerator=RatioPart(field_id="f_refund", aggregation="sum"),
            denominator=RatioPart(field_id="f_qty", aggregation="sum"),
        )
        parsed = parse_definition(v2.model_dump())
        assert isinstance(parsed, MetricDefinitionV2)
        assert parsed.numerator.field_id == "f_refund"
        assert parsed.denominator.aggregation == "sum"
        assert parsed.scale == 100

    def test_v2_json_string_round_trip(self):
        v2 = MetricDefinitionV2(
            numerator=RatioPart(field_id="f_a", aggregation="avg"),
            denominator=RatioPart(field_id="f_b", aggregation="count"),
        )
        raw = json.dumps(v2.model_dump(), ensure_ascii=False)
        parsed = parse_definition(raw)
        assert isinstance(parsed, MetricDefinitionV2)
        assert parsed == v2

    def test_v1_json_string_still_works(self):
        raw = json.dumps(
            {"version": "v1", "field_id": "f_amount", "aggregation": "sum"},
            ensure_ascii=False,
        )
        parsed = parse_definition(raw)
        assert isinstance(parsed, MetricDefinitionV1)

    @pytest.mark.parametrize("bad_raw", [
        {"version": "v3", "field_id": "f", "aggregation": "sum"},
        {"field_id": "f", "aggregation": "sum"},           # 缺 version 不猜
        {"version": "v2"},                                  # v2 缺分子分母
    ])
    def test_unknown_or_missing_version_rejected(self, bad_raw):
        with pytest.raises(MetricValidationError):
            parse_definition(bad_raw)

    def test_invalid_json_string_rejected(self):
        with pytest.raises(MetricValidationError):
            parse_definition("{not json")

    def test_v1_zero_regression(self):
        """存量 v1 行为不变：默认 version=v1、严格模式仍拒未知键。"""
        v1 = MetricDefinitionV1(field_id="f_amount", aggregation="sum")
        assert v1.version == "v1"
        with pytest.raises(ValidationError):
            MetricDefinitionV1(field_id="f_a", aggregation="sum", extra=1)
