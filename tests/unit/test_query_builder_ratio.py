"""DP-034 QueryBuilder 比值（v2）指标编译测试。

覆盖：SQL 形态（NULLIF 除零保护、scale 浮点乘）、输出列元数据、
真实 SQLite 执行语义（浮点除法、分母 0 → NULL）、QueryPolicy 安全校验。
"""

import sqlite3

import pytest

from datapilot.domain.metrics.metric_definition import MetricDefinition
from datapilot.domain.query.query_plan import (
    ExecutionCatalog,
    ExecutionField,
    QueryBuildError,
)
from datapilot.domain.schemas.analysis_intent import (
    AnalysisIntent,
    FieldRef,
    MetricMeasure,
)

INTERNAL_TABLE = "ds_abc123def456abc123def456abc123de"


def _ratio_metric(
    metric_id: str,
    num_field: str, num_agg: str,
    den_field: str, den_agg: str,
    scale: int = 1,
) -> MetricDefinition:
    import json
    definition_json = json.dumps({
        "version": "v2", "kind": "ratio", "scale": scale,
        "numerator": {"field_id": num_field, "aggregation": num_agg},
        "denominator": {"field_id": den_field, "aggregation": den_agg},
    }, ensure_ascii=False, separators=(",", ":"))
    return MetricDefinition(
        metric_id=metric_id,
        dataset_id="ds_test",
        name=metric_id,
        description=None,
        definition_json=definition_json,
        field_id=num_field,
        aggregation=num_agg,
        time_field_id=None,
        status="active",
        created_at="2026-12-08T10:00:00+00:00",
        updated_at="2026-12-08T10:00:00+00:00",
    )


def _exec_catalog(metrics: dict) -> ExecutionCatalog:
    fields = (
        ExecutionField("f_amount", "c_0", "number", 0),
        ExecutionField("f_order_id", "c_1", "text", 1),
        ExecutionField("f_refund", "c_2", "number", 2),
        ExecutionField("f_qty", "c_3", "number", 3),
        ExecutionField("f_channel", "c_4", "text", 4),
    )
    return ExecutionCatalog(
        dataset_id="ds_test",
        internal_table_name=INTERNAL_TABLE,
        fields=fields,
        metrics=metrics,  # type: ignore[arg-type]
    )


def _intent(**kw) -> AnalysisIntent:
    base = dict(
        schema_version="1.0",
        dataset_id="ds_test",
        dimensions=[],
        time_range=None,
        filters=[],
        order_by=[],
    )
    base.update(kw)
    return AnalysisIntent(**base)


def _aov_metric() -> MetricDefinition:
    """客单价式：SUM(amount) ÷ COUNT_DISTINCT(order_id)，scale=1。"""
    return _ratio_metric("m_aov", "f_amount", "sum", "f_order_id", "count_distinct", 1)


def _rate_metric() -> MetricDefinition:
    """退货率式：SUM(refund) ÷ SUM(qty) × 100%，scale=100。"""
    return _ratio_metric("m_rate", "f_refund", "sum", "f_qty", "sum", 100)


# ---------------------------------------------------------------------------
# SQL 形态（BR-028/EX-026）
# ---------------------------------------------------------------------------

class TestRatioSqlShape:
    def test_nullif_division_guard_present(self):
        from datapilot.services.query_builder import build_query
        catalog = _exec_catalog({"m_aov": _aov_metric()})
        plan = build_query(
            _intent(measure=MetricMeasure(kind="metric", metric_id="m_aov")), catalog
        )
        assert "NULLIF(" in plan.data_sql
        assert "/" in plan.data_sql

    def test_scale_100_multiplied_in_numerator(self):
        from datapilot.services.query_builder import build_query
        catalog = _exec_catalog({"m_rate": _rate_metric()})
        plan = build_query(
            _intent(measure=MetricMeasure(kind="metric", metric_id="m_rate")), catalog
        )
        assert "* 100.0" in plan.data_sql

    def test_scale_1_float_promotion(self):
        """scale=1 也要乘 1.0，避免 SQLite 整数除法截断（7/2 必须是 3.5）。"""
        from datapilot.services.query_builder import build_query
        catalog = _exec_catalog({"m_aov": _aov_metric()})
        plan = build_query(
            _intent(measure=MetricMeasure(kind="metric", metric_id="m_aov")), catalog
        )
        assert "* 1.0" in plan.data_sql

    def test_output_column_meta(self):
        from datapilot.services.query_builder import build_query
        catalog = _exec_catalog({"m_aov": _aov_metric()})
        plan = build_query(
            _intent(measure=MetricMeasure(kind="metric", metric_id="m_aov")), catalog
        )
        assert len(plan.output_columns) == 1
        col = plan.output_columns[0]
        assert col.name == "ratio_m_aov"
        assert col.data_type == "real"

    def test_v1_metric_zero_regression(self):
        """v1 指标编译形态不变：无 NULLIF、alias 仍 sum_{metric_id}。"""
        from datapilot.services.query_builder import build_query
        import json
        m = MetricDefinition(
            metric_id="m_sales", dataset_id="ds_test", name="销售额", description=None,
            definition_json=json.dumps(
                {"version": "v1", "field_id": "f_amount", "aggregation": "sum"},
                separators=(",", ":"),
            ),
            field_id="f_amount", aggregation="sum", time_field_id=None,
            status="active",
            created_at="2026-12-08T10:00:00+00:00", updated_at="2026-12-08T10:00:00+00:00",
        )
        catalog = _exec_catalog({"m_sales": m})
        plan = build_query(
            _intent(measure=MetricMeasure(kind="metric", metric_id="m_sales")), catalog
        )
        assert "NULLIF" not in plan.data_sql
        assert plan.output_columns[0].name == "sum_m_sales"

    def test_unknown_metric_still_rejected(self):
        from datapilot.services.query_builder import build_query
        catalog = _exec_catalog({})
        with pytest.raises(QueryBuildError):
            build_query(
                _intent(measure=MetricMeasure(kind="metric", metric_id="m_nope")), catalog
            )


# ---------------------------------------------------------------------------
# 真实执行语义（浮点除法 + 除零 NULL）
# ---------------------------------------------------------------------------

def _run(plan, rows):
    """在内存 SQLite 建内部表并执行 plan，返回行列表。"""
    conn = sqlite3.connect(":memory:")
    conn.execute(
        f'CREATE TABLE "{INTERNAL_TABLE}" '
        '("c_0" TEXT, "c_1" TEXT, "c_2" TEXT, "c_3" TEXT, "c_4" TEXT)'
    )
    conn.executemany(f'INSERT INTO "{INTERNAL_TABLE}" VALUES (?,?,?,?,?)', rows)
    result = conn.execute(plan.data_sql, plan.data_params).fetchall()
    conn.close()
    return result


class TestRatioExecution:
    def test_float_division_not_truncated(self):
        from datapilot.services.query_builder import build_query
        catalog = _exec_catalog({"m_aov": _aov_metric()})
        plan = build_query(
            _intent(measure=MetricMeasure(kind="metric", metric_id="m_aov")), catalog
        )
        # 3 + 4 = 7，2 个订单 → 3.5（整数除法会错成 3）
        rows = [("3", "A", "0", "1", "X"), ("4", "B", "0", "1", "X")]
        value = _run(plan, rows)[0][0]
        assert value == 3.5

    def test_zero_denominator_returns_null(self):
        """EX-026/BR-028：分母为 0 → NULL，不得返回 0。"""
        from datapilot.services.query_builder import build_query
        catalog = _exec_catalog({"m_rate": _rate_metric()})
        plan = build_query(
            _intent(measure=MetricMeasure(kind="metric", metric_id="m_rate")), catalog
        )
        rows = [("1", "A", "0", "0", "X")]  # SUM(qty)=0
        value = _run(plan, rows)[0][0]
        assert value is None

    def test_ratio_per_group(self):
        """分组查询：每组独立聚合再相除。"""
        from datapilot.services.query_builder import build_query
        catalog = _exec_catalog({"m_rate": _rate_metric()})
        plan = build_query(
            _intent(
                measure=MetricMeasure(kind="metric", metric_id="m_rate"),
                dimensions=[FieldRef(field_id="f_channel")],
            ),
            catalog,
        )
        rows = [
            ("1", "A", "2", "2", "X"),   # X: 2*100/2 = 100.0
            ("1", "B", "1", "4", "Y"),   # Y: 1*100/4 = 25.0
            ("1", "C", "0", "0", "Z"),   # Z: 0/0 → NULL
        ]
        result = {row[0]: row[1] for row in _run(plan, rows)}
        assert result["X"] == 100.0
        assert result["Y"] == 25.0
        assert result["Z"] is None

    def test_count_distinct_denominator(self):
        from datapilot.services.query_builder import build_query
        catalog = _exec_catalog({"m_aov": _aov_metric()})
        plan = build_query(
            _intent(measure=MetricMeasure(kind="metric", metric_id="m_aov")), catalog
        )
        rows = [("10", "A", "0", "1", "X"), ("20", "A", "0", "1", "X")]
        # SUM=30，去重订单 1 个 → 30.0
        value = _run(plan, rows)[0][0]
        assert value == 30.0


# ---------------------------------------------------------------------------
# QueryPolicy：比值 SQL 必须通过安全校验（NULLIF 进函数白名单）
# ---------------------------------------------------------------------------

class TestRatioPolicySafety:
    @pytest.mark.parametrize("mid,metric", [("m_aov", _aov_metric()), ("m_rate", _rate_metric())])
    def test_ratio_sql_passes_policy(self, mid, metric):
        from datapilot.services.query_builder import build_query
        from datapilot.services.query_policy import validate_plan
        catalog = _exec_catalog({mid: metric})
        plan = build_query(
            _intent(measure=MetricMeasure(kind="metric", metric_id=mid)), catalog
        )
        validate_plan(plan, catalog)
