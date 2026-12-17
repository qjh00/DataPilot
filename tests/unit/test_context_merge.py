"""DP-013：ContextMergeService 单元测试（程序侧确定性多轮合并）。"""

from __future__ import annotations

import pytest

from datapilot.domain.catalog import CatalogField, CatalogMetric, DatasetCatalog
from datapilot.domain.query.query_plan import ExecutionCatalog, ExecutionField
from datapilot.domain.schemas import (
    AnalysisIntent,
    ClarificationQuestion,
    ClarificationRequest,
    FieldMeasure,
    FieldRef,
    Filter,
    MetricMeasure,
)
from datapilot.services.context_merge_service import merge_context


# ---------------------------------------------------------------------------
# 构造辅助
# ---------------------------------------------------------------------------

def _catalog() -> tuple[DatasetCatalog, ExecutionCatalog]:
    ds = DatasetCatalog(
        dataset_id="ds_test",
        fields=(
            CatalogField("f_amt", "order_amount", "number"),
            CatalogField("f_ch", "channel", "text"),
            CatalogField("f_date", "order_date", "date"),
        ),
        metrics=(CatalogMetric("m_sales", "销售金额"),),
    )
    exec = ExecutionCatalog(
        dataset_id="ds_test",
        internal_table_name="ds_abc123def456abc123def456abc123de",
        fields=(
            ExecutionField("f_amt", "c_0", "number", 0),
            ExecutionField("f_ch", "c_1", "text", 1),
            ExecutionField("f_date", "c_2", "date", 2),
        ),
        metrics={},
    )
    return ds, exec


def _prev_intent(**kw_overrides) -> AnalysisIntent:
    base = AnalysisIntent(
        schema_version="1.0",
        dataset_id="ds_test",
        measure=FieldMeasure(kind="field", field_id="f_amt", aggregation="sum"),
        dimensions=[],
        time_range=None,
        filters=[],
        order_by=[],
    )
    if kw_overrides:
        return base.model_copy(update=kw_overrides)
    return base


def _clarification(missing, field="metric") -> ClarificationRequest:
    question_id = "q_1"
    mapping = {
        "metric": "opt_m",
        "field": "opt_f",
        "time": "opt_t",
        "dim": "opt_d",
    }
    option_ids = [mapping[field]]
    return ClarificationRequest(
        schema_version="1.0",
        missing=list(missing),
        questions=[
            ClarificationQuestion(
                question_id=question_id,
                text="请选择",
                kind="single_choice",
                option_ids=option_ids,
            )
        ],
    )


# ---------------------------------------------------------------------------
# 基础合并：metric / field / time_range / dimensions / filter / aggregation
# ---------------------------------------------------------------------------

class TestMergeMetric:
    def test_metric_override_measure(self):
        ds, exec_c = _catalog()
        prev = _prev_intent()
        clar = _clarification(["metric"], field="metric")
        merged = merge_context(prev, clar, {"q_1": "opt_m"}, ds, exec_c)
        assert merged is not None
        assert merged.measure.kind == "metric"
        assert merged.measure.metric_id == "m_sales"


class TestMergeField:
    def test_field_override_measure(self):
        ds, exec_c = _catalog()
        prev = _prev_intent()
        clar = _clarification(["field"], field="field")
        merged = merge_context(prev, clar, {"q_1": "opt_f"}, ds, exec_c)
        assert merged is not None
        assert merged.measure.kind == "field"
        assert merged.measure.field_id == "f_ch"


class TestMergeTimeRange:
    def test_time_range_override(self):
        ds, exec_c = _catalog()
        prev = _prev_intent()
        clar = _clarification(["time_range"], field="time")
        merged = merge_context(prev, clar, {"q_1": "opt_t"}, ds, exec_c)
        assert merged is not None
        assert merged.time_range is not None
        assert merged.time_range.field_id == "f_date"


class TestMergeDimensions:
    def test_dimension_append(self):
        ds, exec_c = _catalog()
        prev = _prev_intent()
        clar = _clarification(["dimensions"], field="dim")
        merged = merge_context(prev, clar, {"q_1": "opt_d"}, ds, exec_c)
        assert merged is not None
        assert len(merged.dimensions) == 1
        assert merged.dimensions[0].field_id == "f_ch"


class TestMergeFilter:
    def test_filter_append(self):
        ds, exec_c = _catalog()
        prev = _prev_intent()
        clar = ClarificationRequest(
            schema_version="1.0",
            missing=["filter_value"],
            questions=[
                ClarificationQuestion(
                    question_id="q_1",
                    text="渠道是什么？",
                    kind="single_choice",
                    option_ids=["opt_jd"],
                )
            ],
        )
        merged = merge_context(prev, clar, {"q_1": "opt_jd"}, ds, exec_c)
        assert merged is not None
        assert len(merged.filters) == 1


class TestMergeAggregation:
    def test_aggregation_override(self):
        ds, exec_c = _catalog()
        prev = _prev_intent()  # sum
        clar = ClarificationRequest(
            schema_version="1.0",
            missing=["aggregation"],
            questions=[
                ClarificationQuestion(
                    question_id="q_1",
                    text="聚合方式",
                    kind="single_choice",
                    option_ids=["opt_avg"],
                )
            ],
        )
        merged = merge_context(prev, clar, {"q_1": "opt_avg"}, ds, exec_c)
        assert merged is not None
        assert merged.measure.kind == "field"
        assert merged.measure.aggregation == "avg"


# ---------------------------------------------------------------------------
# 合并失败 → 返回 None（不是抛异常）
# ---------------------------------------------------------------------------

class TestMergeFailSilently:
    def test_unknown_option_id_returns_none(self):
        ds, exec_c = _catalog()
        prev = _prev_intent()
        clar = _clarification(["metric"], field="metric")
        assert merge_context(prev, clar, {"q_1": "opt_unknown"}, ds, exec_c) is None

    def test_kind_text_question_not_handled(self):
        ds, exec_c = _catalog()
        prev = _prev_intent()
        clar = ClarificationRequest(
            schema_version="1.0",
            missing=["metric"],
            questions=[
                ClarificationQuestion(
                    question_id="q_1",
                    text="请输入指标",
                    kind="text",
                    option_ids=[],
                )
            ],
        )
        assert merge_context(prev, clar, {"q_1": "随便填的文本"}, ds, exec_c) is None

    def test_unrecognized_missing_returns_none(self):
        ds, exec_c = _catalog()
        prev = _prev_intent()
        clar = ClarificationRequest(
            schema_version="1.0",
            missing=["dataset_id"],
            questions=[
                ClarificationQuestion(
                    question_id="q_1",
                    text="切换数据集",
                    kind="single_choice",
                    option_ids=["opt_ds2"],
                )
            ],
        )
        assert merge_context(prev, clar, {"q_1": "opt_ds2"}, ds, exec_c) is None


# ---------------------------------------------------------------------------
# Catalog 校验失败 → 返回 None
# ---------------------------------------------------------------------------

class TestMergeCatalogValidation:
    def test_unknown_metric_option_returns_none(self):
        """option_id 解析索引超出 catalog.metrics 范围 → None。"""
        ds, exec_c = _catalog()
        prev = _prev_intent()
        clar = _clarification(["metric"], field="metric")
        # opt_m_2 对应 index 1，但 catalog 只有 1 个 metric → None
        assert merge_context(prev, clar, {"q_1": "opt_m_2"}, ds, exec_c) is None


# ---------------------------------------------------------------------------
# 多缺失 item
# ---------------------------------------------------------------------------

class TestMergeMultipleMissing:
    def test_both_merged(self):
        ds, exec_c = _catalog()
        prev = _prev_intent()
        clar = ClarificationRequest(
            schema_version="1.0",
            missing=["metric", "dimensions"],
            questions=[
                ClarificationQuestion(
                    question_id="q_m",
                    text="指标",
                    kind="single_choice",
                    option_ids=["opt_m"],
                ),
                ClarificationQuestion(
                    question_id="q_d",
                    text="维度",
                    kind="single_choice",
                    option_ids=["opt_d"],
                ),
            ],
        )
        merged = merge_context(prev, clar, {"q_m": "opt_m", "q_d": "opt_d"}, ds, exec_c)
        assert merged is not None
        assert merged.measure.kind == "metric"
        assert len(merged.dimensions) == 1
