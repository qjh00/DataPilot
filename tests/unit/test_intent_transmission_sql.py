"""DP-022a 意图字段透传契约测试（SQL 层 + 列名翻译）。

SpecDD 依据：specs/11-increment-prd-v0.2.md DP-022 透传矩阵。
范围：组合场景（多字段同时生效）的 SQL 断言 + 结果列名翻译断言。
不重复既有单字段用例（test_query_builder.py / test_intent_schemas.py）。
"""
from __future__ import annotations

from datapilot.domain.catalog import CatalogField, DatasetCatalog
from datapilot.domain.query.query_plan import ExecutionCatalog, ExecutionField
from datapilot.domain.schemas.analysis_intent import AnalysisIntent
from datapilot.services.analysis_orchestrator import AnalysisOrchestrator
from datapilot.services.query_builder import build_query

SCHEMA = "1.0"
DATASET_ID = "ds_test"
TABLE = "ds_0123456789abcdef0123456789abcdef"


def _catalog() -> ExecutionCatalog:
    return ExecutionCatalog(
        dataset_id=DATASET_ID,
        internal_table_name=TABLE,
        fields=(
            ExecutionField("order_id", "c_0", "text", 0),
            ExecutionField("order_date", "c_1", "date", 1),
            ExecutionField("category_code", "c_2", "text", 2),
            ExecutionField("quantity", "c_3", "integer", 3),
            ExecutionField("amount", "c_4", "real", 4),
            ExecutionField("status", "c_5", "text", 5),
        ),
    )


def _intent(**overrides) -> AnalysisIntent:
    base = {
        "schema_version": SCHEMA,
        "dataset_id": DATASET_ID,
        "measure": {"kind": "field", "field_id": "amount", "aggregation": "sum"},
        "dimensions": [],
        "time_range": None,
        "filters": [],
        "order_by": [],
        "limit": None,
    }
    base.update(overrides)
    return AnalysisIntent.model_validate(base)


# ---------- 组合场景：SQL 层透传 ----------


def test_combo_filters_time_order_limit_all_transit():
    """filters(2) + time_range + order_by + limit 同时存在时逐项透传。"""
    intent = _intent(
        filters=[
            {"field_id": "status", "op": "eq", "value": "paid"},
            {"field_id": "quantity", "op": "between", "value": ["1", "3"]},
        ],
        time_range={
            "kind": "absolute",
            "field_id": "order_date",
            "start": "2026-01-02",
            "end": "2026-01-04",
        },
        order_by=[{"target": "measure", "direction": "desc"}],
        limit=3,
    )
    plan = build_query(intent, _catalog())

    # 过滤值与时间边界全部走绑定参数，不进入 SQL 字符串（选不与内部列名碰撞的值断言）
    for value in ("paid", "2026-01-02", "2026-01-04"):
        assert value not in plan.data_sql
    assert set(("paid", "1", "3", "2026-01-02", "2026-01-04")) <= set(
        plan.data_params
    )
    # WHERE 多条件、ORDER BY、LIMIT(limit+1 探测) 同时生效
    assert plan.data_sql.count("?") >= 5
    assert "ORDER BY" in plan.data_sql
    assert plan.data_sql.rstrip().endswith("LIMIT 4")
    assert plan.probe_limit == 4


def test_combo_dimensions_filters_order_group_by():
    """dimensions + filters + order_by(dimension) 组合：GROUP BY 与排序同时生效。"""
    intent = _intent(
        dimensions=[{"field_id": "category_code"}],
        filters=[{"field_id": "status", "op": "in", "value": ["paid", "refunded"]}],
        order_by=[{"target": "dimension", "field_id": "category_code", "direction": "asc"}],
    )
    plan = build_query(intent, _catalog())

    assert "GROUP BY" in plan.data_sql
    assert "ORDER BY" in plan.data_sql
    assert plan.data_params == ("paid", "refunded")
    # 输出列：维度列在前，聚合列在后
    assert [c.name for c in plan.output_columns] == ["category_code", "sum_amount"]


def test_combo_relative_time_in_filter_and_limit():
    """relative time_range + in 过滤 + limit 组合：时间锚点子查询与 LIMIT 探测共存。"""
    intent = _intent(
        time_range={
            "kind": "relative",
            "field_id": "order_date",
            "value": 1,
            "unit": "month",
            "anchor": "dataset_max_date",
        },
        filters=[{"field_id": "status", "op": "ne", "value": "refunded"}],
        limit=5,
    )
    plan = build_query(intent, _catalog())

    assert "SELECT MAX(" in plan.data_sql
    assert "-1 month" in plan.data_params
    assert "refunded" in plan.data_params
    assert "refunded" not in plan.data_sql
    assert plan.data_sql.rstrip().endswith("LIMIT 6")


def test_combo_limit_does_not_affect_count_sql():
    """组合场景下 count 查询仍不带 LIMIT，用于精确总行数。"""
    intent = _intent(
        filters=[{"field_id": "quantity", "op": "gte", "value": "1"}],
        order_by=[{"target": "measure", "direction": "desc"}],
        limit=3,
    )
    plan = build_query(intent, _catalog())

    assert "LIMIT" not in plan.count_sql
    assert "ORDER BY" not in plan.count_sql
    assert plan.count_params == plan.data_params[:1]


def test_combo_invalid_inputs_rejected_at_schema():
    """边界拒绝在 Schema 层完成（不进入构建）：in 空列表、limit 非法。"""
    import pytest

    with pytest.raises(ValueError):
        _intent(filters=[{"field_id": "status", "op": "in", "value": []}])
    with pytest.raises(ValueError):
        _intent(limit=0)


# ---------- 列名翻译：聚合后缀与维度 ----------


def _cn_catalog() -> DatasetCatalog:
    return DatasetCatalog(
        dataset_id=DATASET_ID,
        fields=(
            CatalogField("amount", "金额", "real"),
            CatalogField("category_code", "品类", "text"),
        ),
        metrics=(),
    )


def test_translate_dimension_and_detail_passthrough():
    f = AnalysisOrchestrator._translate_column_meta_name
    assert f("category_code", _cn_catalog()) == "品类"
    assert f("amount", _cn_catalog()) == "金额"


def test_translate_aggregation_suffixes():
    f = AnalysisOrchestrator._translate_column_meta_name
    assert f("sum_amount", _cn_catalog()) == "金额合计"
    assert f("avg_amount", _cn_catalog()) == "金额平均"
    assert f("min_amount", _cn_catalog()) == "金额最小"
    assert f("max_amount", _cn_catalog()) == "金额最大"
    assert f("count_amount", _cn_catalog()) == "金额数量"


def test_translate_count_distinct_suffix():
    """count_distinct 列名必须翻译（透传矩阵：6 种聚合全覆盖）。"""
    f = AnalysisOrchestrator._translate_column_meta_name
    assert f("count_distinct_amount", _cn_catalog()) == "金额去重数量"


def test_translate_unknown_name_falls_back_to_original():
    f = AnalysisOrchestrator._translate_column_meta_name
    assert f("sum_unknown_field", _cn_catalog()) == "sum_unknown_field"
    assert f("not_a_field", _cn_catalog()) == "not_a_field"


def test_translate_catalog_none_passthrough():
    f = AnalysisOrchestrator._translate_column_meta_name
    assert f("sum_amount", None) == "sum_amount"
