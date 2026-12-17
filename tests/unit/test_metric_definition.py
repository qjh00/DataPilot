"""DP-012 领域层测试：MetricDefinition 数据类 + MetricDefinitionV1 schema。"""

import json

import pytest
from pydantic import ValidationError

from datapilot.domain.metrics.metric_definition import (
    MetricDefinition,
    MetricDefinitionV1,
    MetricStatus,
)


# ---------------------------------------------------------------------------
# MetricDefinitionV1 schema
# ---------------------------------------------------------------------------

class TestMetricDefinitionV1Schema:
    def test_valid_minimal(self):
        d = MetricDefinitionV1(field_id="field_abc", aggregation="sum")
        assert d.version == "v1"
        assert d.field_id == "field_abc"
        assert d.aggregation == "sum"

    def test_valid_full(self):
        raw = {
            "version": "v1",
            "field_id": "field_abc",
            "aggregation": "count_distinct",
        }
        d = MetricDefinitionV1(**raw)
        assert d.version == "v1"
        assert d.field_id == "field_abc"
        assert d.aggregation == "count_distinct"

    @pytest.mark.parametrize("field", [
        "", "x" * 65,
    ])
    def test_field_id_rejects_empty_too_long(self, field):
        with pytest.raises(ValidationError):
            MetricDefinitionV1(field_id=field, aggregation="sum")

    @pytest.mark.parametrize("agg", [
        "sum", "avg", "count", "count_distinct", "min", "max",
    ])
    def test_all_supported_aggregations_pass(self, agg):
        MetricDefinitionV1(field_id="field_abc", aggregation=agg)

    @pytest.mark.parametrize("agg", [
        "median", "percentile", "sum_if", "A+B", "", "1=1",
    ])
    def test_unsupported_aggregation_rejected(self, agg):
        with pytest.raises(ValidationError):
            MetricDefinitionV1(field_id="field_abc", aggregation=agg)

    def test_wrong_version_rejected(self):
        with pytest.raises(ValidationError):
            MetricDefinitionV1(version="v2", field_id="f1", aggregation="sum")

    def test_missing_field_id_rejected(self):
        with pytest.raises(ValidationError):
            MetricDefinitionV1(aggregation="sum")  # type: ignore[call-arg]

    def test_missing_aggregation_rejected(self):
        with pytest.raises(ValidationError):
            MetricDefinitionV1(field_id="f1")  # type: ignore[call-arg]

    def test_extra_fields_rejected(self):
        with pytest.raises(ValidationError):
            MetricDefinitionV1(
                field_id="f1",
                aggregation="sum",
                extra="nope",  # STRICT_CONFIG rejects extra
            )


# ---------------------------------------------------------------------------
# MetricDefinition dataclass
# ---------------------------------------------------------------------------

def _make_def(**kw):
    base = dict(
        metric_id="metric_abc",
        dataset_id="dataset_xyz",
        name="销售金额",
        description="全部有效订单的商品金额总和",
        definition_json=json.dumps(
            {"version": "v1", "field_id": "field_abc", "aggregation": "sum"},
            ensure_ascii=False,
        ),
        field_id="field_abc",
        aggregation="sum",
        time_field_id=None,
        status="active",
        created_at="2026-12-05T10:00:00+00:00",
        updated_at="2026-12-05T10:00:00+00:00",
    )
    base.update(kw)
    return MetricDefinition(**base)


class TestMetricDefinitionDataclass:
    def test_defaults(self):
        m = _make_def()
        assert m.metric_id == "metric_abc"
        assert m.dataset_id == "dataset_xyz"
        assert m.name == "销售金额"
        assert m.field_id == "field_abc"
        assert m.aggregation == "sum"
        assert m.status == MetricStatus.ACTIVE
        assert m.time_field_id is None

    def test_status_accepts_known(self):
        for s in ("active", "draft", "disabled"):
            m = _make_def(status=s)
            assert m.status == s

    def test_frozen(self):
        m = _make_def()
        with pytest.raises(Exception):
            m.name = "xxx"  # noqa

    def test_definition_json_valid_parsed(self):
        m = _make_def()
        parsed = json.loads(m.definition_json)
        assert parsed["field_id"] == "field_abc"
        assert parsed["aggregation"] == "sum"
