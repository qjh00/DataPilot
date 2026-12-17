"""DP-012 QueryBuilder metric measure 编译测试。

核心设计：metric measure 展开后 = 同 field measure 编译，SQL + params 应完全一致。
"""

import pytest

from datapilot.domain.catalog import CatalogMetric
from datapilot.domain.query.query_plan import (
    ExecutionCatalog,
    ExecutionField,
    QueryBuildError,
    QueryPlan,
)
from datapilot.domain.schemas.analysis_intent import (
    AnalysisIntent,
    FieldMeasure,
    MetricMeasure,
)
from datapilot.services.query_builder import build_query


def _exec_catalog(with_metric: bool = True) -> ExecutionCatalog:
    """构造一个典型 ExecutionCatalog：数字 + 文本 + 日期字段。"""
    fields = (
        ExecutionField("f_amount", "c_0", "number", 0),
        ExecutionField("f_order_id", "c_1", "text", 1),
        ExecutionField("f_channel", "c_2", "text", 2),
        ExecutionField("f_date", "c_3", "date", 3),
    )
    catalog = ExecutionCatalog(
        dataset_id="ds_test",
        internal_table_name="ds_abc123def456abc123def456abc123de",
        fields=fields,
    )
    if with_metric:
        from datapilot.domain.metrics.metric_definition import MetricDefinition
        metric_def = MetricDefinition(
            metric_id="m_sales",
            dataset_id="ds_test",
            name="销售金额",
            description="销售总额",
            definition_json='{"version":"v1","field_id":"f_amount","aggregation":"sum"}',
            field_id="f_amount",
            aggregation="sum",
            time_field_id=None,
            status="active",
            created_at="2026-12-05T10:00:00+00:00",
            updated_at="2026-12-05T10:00:00+00:00",
        )
        catalog = ExecutionCatalog(
            dataset_id=catalog.dataset_id,
            internal_table_name=catalog.internal_table_name,
            fields=catalog.fields,
            metrics={"m_sales": metric_def},  # type: ignore[arg-type]  # DP-012 起 metrics 字段
        )
    return catalog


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


def _field_intent() -> AnalysisIntent:
    """原始 field measure：sum(f_amount)。"""
    return _intent(measure=FieldMeasure(kind="field", field_id="f_amount", aggregation="sum"))


def _metric_intent() -> AnalysisIntent:
    """metric measure：展开后同样是 sum(f_amount)。"""
    return _intent(measure=MetricMeasure(kind="metric", metric_id="m_sales"))


# ---------------------------------------------------------------------------
# 核心同源性：metric measure = field measure 编译结果
# ---------------------------------------------------------------------------

class TestMetricExpansionEqualsField:
    def test_same_params_and_expression(self):
        """metric 展开 = 同 field measure：data_params + count_sql + count_params 完全相同；
        data_sql 只有 alias 不同（metric 用 metric_id，field 用 field_id）。"""
        catalog = _exec_catalog()
        plan_field = build_query(_field_intent(), catalog)
        plan_metric = build_query(_metric_intent(), catalog)
        # params 必须完全一致
        assert plan_metric.data_params == plan_field.data_params
        assert plan_metric.count_sql == plan_field.count_sql
        assert plan_metric.count_params == plan_field.count_params
        # 表达式主体（去掉末尾 alias）相同——比较到 alias 前的部分
        def _strip_alias(sql: str) -> str:
            # 去掉最后一个 AS 别名部分
            idx = sql.rfind("AS ")
            if idx < 0:
                return sql
            return sql[:idx]
        assert _strip_alias(plan_metric.data_sql) == _strip_alias(plan_field.data_sql)

    def test_output_column_uses_metric_id_not_field_id(self):
        """metric 展开后的输出列别名应该用 metric_id（用户视角），
        而不是 field_xxx（内部技术标识）。"""
        catalog = _exec_catalog()
        plan = build_query(_metric_intent(), catalog)
        assert len(plan.output_columns) == 1
        col = plan.output_columns[0]
        assert col.name == "sum_m_sales"  # metric 视角
        assert col.source_field_id == "f_amount"  # 内部仍指向 field
        assert col.aggregation == "sum"

    def test_field_measure_unchanged(self):
        """原始 field measure 走原来的路径，alias 仍是 sum_f_amount。"""
        catalog = _exec_catalog()
        plan = build_query(_field_intent(), catalog)
        assert len(plan.output_columns) == 1
        col = plan.output_columns[0]
        assert col.name == "sum_f_amount"
        assert col.source_field_id == "f_amount"


# ---------------------------------------------------------------------------
# metric measure + dimensions
# ---------------------------------------------------------------------------

class TestMetricWithDimensions:
    def test_group_by_works(self):
        from datapilot.domain.schemas.analysis_intent import FieldRef
        intent = _intent(
            measure=MetricMeasure(kind="metric", metric_id="m_sales"),
            dimensions=[FieldRef(field_id="f_channel")],
        )
        catalog = _exec_catalog()
        plan = build_query(intent, catalog)
        # GROUP BY 应该存在
        assert "GROUP BY" in plan.data_sql
        # 维度列先于聚合列
        assert len(plan.output_columns) == 2
        assert plan.output_columns[0].source_field_id == "f_channel"
        assert plan.output_columns[1].name == "sum_m_sales"


# ---------------------------------------------------------------------------
# 错误场景
# ---------------------------------------------------------------------------

class TestMetricErrors:
    def test_unknown_metric_id_rejected(self):
        catalog = _exec_catalog(with_metric=False)  # 没有 metrics
        intent = _intent(measure=MetricMeasure(kind="metric", metric_id="m_unknown"))
        with pytest.raises(QueryBuildError):
            build_query(intent, catalog)

    def test_metric_without_metrics_dict_rejected(self):
        catalog = _exec_catalog(with_metric=False)
        intent = _intent(measure=MetricMeasure(kind="metric", metric_id="m_sales"))
        with pytest.raises(QueryBuildError):
            build_query(intent, catalog)


# ---------------------------------------------------------------------------
# 过滤 + metric
# ---------------------------------------------------------------------------

class TestMetricWithFilter:
    def test_filter_combined(self):
        from datapilot.domain.schemas.analysis_intent import Filter
        intent = _intent(
            measure=MetricMeasure(kind="metric", metric_id="m_sales"),
            filters=[Filter(field_id="f_channel", op="eq", value="JD")],
        )
        catalog = _exec_catalog()
        plan = build_query(intent, catalog)
        assert "WHERE" in plan.data_sql
        assert plan.data_params.count("JD") == 1  # 只作为绑定参数出现一次
        # 参数化，不内联进 SQL 字符串
        assert "JD" not in plan.data_sql.replace("?", "")
        assert "c_2" in plan.data_sql  # f_channel 内部列名
        assert "?" in plan.data_sql  # 过滤值参数化


# ---------------------------------------------------------------------------
# 不同 aggregation 的 metric
# ---------------------------------------------------------------------------

class TestMetricDifferentAggregations:
    @pytest.mark.parametrize("agg", ["sum", "avg", "count_distinct"])
    def test_different_aggregation_expansion(self, agg):
        from datapilot.domain.metrics.metric_definition import MetricDefinition

        catalog = ExecutionCatalog(
            dataset_id="ds_test",
            internal_table_name="ds_abc123def456abc123def456abc123de",
            fields=(
                ExecutionField("f_amount", "c_0", "number", 0),
                ExecutionField("f_name", "c_1", "text", 1),
            ),
            metrics={
                "m_test": MetricDefinition(
                    metric_id="m_test",
                    dataset_id="ds_test",
                    name="测试",
                    description=None,
                    definition_json=f'{{"version":"v1","field_id":"f_amount","aggregation":"{agg}"}}',
                    field_id="f_amount",
                    aggregation=agg,
                    time_field_id=None,
                    status="active",
                    created_at="2026-12-05T10:00:00+00:00",
                    updated_at="2026-12-05T10:00:00+00:00",
                )
            },  # type: ignore[arg-type]
        )
        intent = _intent(measure=MetricMeasure(kind="metric", metric_id="m_test"))
        plan = build_query(intent, catalog)
        # SQLAlchemy 生成标准 SQL 形式：sum(...) / avg(...) / COUNT(DISTINCT "col")
        sql_upper = plan.data_sql.upper()
        if agg == "count_distinct":
            assert "COUNT(DISTINCT" in sql_upper
        else:
            assert f"{agg.upper()}(" in sql_upper


# ---------------------------------------------------------------------------
# QueryPolicy AST 层：metric measure 展开后的 SQL 必须能通过安全校验
# ---------------------------------------------------------------------------

class TestMetricPolicySafety:
    def test_expanded_sql_passes_policy(self):
        from datapilot.services.query_policy import validate_plan
        catalog = _exec_catalog()
        plan = build_query(_metric_intent(), catalog)
        # 同 field measure 的 SQL 应该通过 AST 校验
        validate_plan(plan, catalog)
