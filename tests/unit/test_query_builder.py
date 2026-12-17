"""DP-006 QueryBuilder 单元测试：意图 → 单表参数化 QueryPlan。

TDD 依据：开发计划 DP-006；先写测试验证未实现时按预期失败。
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from datapilot.domain.query.query_plan import (
    ExecutionCatalog,
    ExecutionField,
    QueryBuildError,
)
from datapilot.domain.schemas.analysis_intent import (
    AbsoluteTimeRange,
    AnalysisIntent,
    FieldMeasure,
    Filter,
    OrderBy,
    RelativeTimeRange,
    RowsMeasure,
)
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


# ---------- 结构：聚合 ----------


def test_sum_field_emits_cast_with_numeric_guard():
    plan = build_query(_intent(), _catalog())
    # 数值聚合必须带 CAST 与数值守卫，且不能让 'N/A' 被当成 0
    assert "SUM(" in plan.data_sql
    assert "CAST(" in plan.data_sql
    # 守卫：只含数字/小数点/正负号且至少一个数字，且至多一个小数点
    assert "NOT GLOB" in plan.data_sql
    assert "GLOB '*[0-9]*'" in plan.data_sql
    assert plan.output_columns[0].name == "sum_amount"


def test_count_field_uses_count_without_cast():
    plan = build_query(
        _intent(measure={"kind": "field", "field_id": "amount", "aggregation": "count"}),
        _catalog(),
    )
    assert "COUNT(" in plan.data_sql
    # count 统计非空，不需要数值守卫 CAST
    assert "CAST(" not in plan.data_sql
    assert plan.output_columns[0].name == "count_amount"


def test_count_distinct_field():
    plan = build_query(
        _intent(
            measure={
                "kind": "field",
                "field_id": "order_id",
                "aggregation": "count_distinct",
            }
        ),
        _catalog(),
    )
    assert "DISTINCT" in plan.data_sql
    assert plan.output_columns[0].name == "count_distinct_order_id"


def test_avg_min_max_are_supported():
    for agg in ("avg", "min", "max"):
        plan = build_query(
            _intent(measure={"kind": "field", "field_id": "amount", "aggregation": agg}),
            _catalog(),
        )
        assert agg.upper() in plan.data_sql
        assert plan.output_columns[0].name == f"{agg}_amount"


def test_rows_measure_selects_all_columns_with_limit_probe():
    plan = build_query(_intent(measure={"kind": "rows"}), _catalog())
    assert plan.data_sql.strip().upper().startswith("SELECT")
    assert "LIMIT" in plan.data_sql
    # 明细查询应选择表的全部内部列
    for field in _catalog().fields:
        assert field.internal_name in plan.data_sql


# ---------- 参数化：值不能进 SQL 字符串 ----------


def test_filter_values_are_bound_not_inlined():
    intent = _intent(
        filters=[{"field_id": "status", "op": "eq", "value": "paid"}],
        order_by=[{"target": "measure", "direction": "desc"}],
    )
    plan = build_query(intent, _catalog())
    assert "paid" not in plan.data_sql
    assert "?" in plan.data_sql
    assert "paid" in plan.data_params


def test_filter_in_expands_to_multiple_params():
    intent = _intent(
        filters=[{"field_id": "status", "op": "in", "value": ["paid", "refunded"]}]
    )
    plan = build_query(intent, _catalog())
    assert plan.data_sql.count("?") >= 2
    assert plan.data_params == ("paid", "refunded")


def test_filter_between_uses_two_params():
    intent = _intent(
        filters=[{"field_id": "amount", "op": "between", "value": ["10", "200"]}]
    )
    plan = build_query(intent, _catalog())
    assert plan.data_params == ("10", "200")


def test_comparison_filters_bind_values():
    for op in ("gt", "gte", "lt", "lte", "ne"):
        intent = _intent(filters=[{"field_id": "amount", "op": op, "value": "100"}])
        plan = build_query(intent, _catalog())
        assert "100" not in plan.data_sql
        assert "100" in plan.data_params


# ---------- 维度 / 排序 / 时间 ----------


def test_dimensions_produce_group_by():
    intent = _intent(
        dimensions=[{"field_id": "category_code"}],
        measure={"kind": "field", "field_id": "amount", "aggregation": "sum"},
    )
    plan = build_query(intent, _catalog())
    assert "GROUP BY" in plan.data_sql
    names = [c.name for c in plan.output_columns]
    assert "category_code" in names
    assert "sum_amount" in names


def test_order_by_measure_and_dimension():
    intent = _intent(
        dimensions=[{"field_id": "category_code"}],
        order_by=[
            {"target": "measure", "direction": "desc"},
            {"target": "dimension", "field_id": "category_code", "direction": "asc"},
        ],
    )
    plan = build_query(intent, _catalog())
    assert "ORDER BY" in plan.data_sql
    assert "DESC" in plan.data_sql
    assert "ASC" in plan.data_sql


def test_absolute_time_range_binds_start_and_end():
    intent = _intent(
        time_range={
            "kind": "absolute",
            "field_id": "order_date",
            "start": "2026-01-01",
            "end": "2026-01-31",
        }
    )
    plan = build_query(intent, _catalog())
    assert "2026-01-01" not in plan.data_sql
    assert "2026-01-01" in plan.data_params
    assert "2026-01-31" in plan.data_params


def test_relative_time_range_uses_scalar_subquery_and_date():
    intent = _intent(
        time_range={
            "kind": "relative",
            "field_id": "order_date",
            "value": 30,
            "unit": "day",
            "anchor": "dataset_max_date",
        }
    )
    plan = build_query(intent, _catalog())
    # 必须用标量子查询取数据集最大日期，不能引入 JOIN
    assert "SELECT" in plan.data_sql
    assert "MAX(" in plan.data_sql
    assert "date(" in plan.data_sql
    assert "JOIN" not in plan.data_sql.upper()


# ---------- 双 SQL：501 探测 + 精确总数 ----------


def test_data_sql_has_probe_limit_and_count_sql_has_no_limit():
    plan = build_query(_intent(), _catalog())
    assert "LIMIT" in plan.data_sql
    assert "LIMIT" not in plan.count_sql.upper()
    # count 是精确总行数，同口径 WHERE
    assert plan.count_sql.strip().upper().startswith("SELECT COUNT(*)")


def test_count_params_match_where_clause():
    intent = _intent(filters=[{"field_id": "status", "op": "eq", "value": "paid"}])
    plan = build_query(intent, _catalog())
    # data 多出 limit/offset 参数；count 只含过滤参数
    assert plan.count_params == ("paid",)


# ---------- 受控错误 ----------


def test_metric_measure_is_not_guessed_as_field():
    intent = _intent(measure={"kind": "metric", "metric_id": "m_any"})
    with pytest.raises(QueryBuildError):
        build_query(intent, _catalog())


def test_unknown_field_id_raises():
    intent = _intent(measure={"kind": "field", "field_id": "nope", "aggregation": "sum"})
    with pytest.raises(QueryBuildError):
        build_query(intent, _catalog())


def test_filter_unknown_field_raises():
    intent = _intent(filters=[{"field_id": "nope", "op": "eq", "value": "x"}])
    with pytest.raises(QueryBuildError):
        build_query(intent, _catalog())


# ---------- CAST 正确性：与独立计算器逐项一致 ----------


def _load_fixture_into_sqlite(fixture_path: Path, catalog: ExecutionCatalog) -> sqlite3.Connection:
    """把夹具 CSV 导入内存 SQLite，空字符串转 NULL（模拟生产导入行为）。"""
    import csv

    conn = sqlite3.connect(":memory:")
    cols = ", ".join(f'"{f.internal_name}" TEXT' for f in catalog.fields)
    conn.execute(f'CREATE TABLE "{catalog.internal_table_name}" ({cols})')
    placeholders = ", ".join("?" for _ in catalog.fields)
    with fixture_path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        field_names = [f.field_id for f in catalog.fields]
        rows = []
        for row in reader:
            values = []
            for name in field_names:
                raw = row.get(name, "")
                values.append(None if raw == "" else raw)
            rows.append(tuple(values))
    conn.executemany(
        f'INSERT INTO "{catalog.internal_table_name}" VALUES ({placeholders})', rows
    )
    conn.commit()
    return conn


@pytest.mark.parametrize(
    "case_id,measure,expected_col",
    [
        ("RAW-006", {"kind": "field", "field_id": "amount", "aggregation": "sum"}, "sum_amount"),
        ("RAW-007", {"kind": "field", "field_id": "amount", "aggregation": "count"}, "count"),
        ("RAW-008", {"kind": "field", "field_id": "order_id", "aggregation": "count_distinct"}, "count_distinct_order_id"),
    ],
)
def test_cast_results_match_independent_calculator(
    built_fixtures, case_id, measure, expected_col
):
    """RAW-006/007/008：QueryBuilder 生成的 SQL 在真实 SQLite 上执行，
    结果必须与独立标准答案计算器一致，特别是 'N/A' 不能被当成 0。"""
    from tests.oracle.independent_calculator import calculate

    fixture_dir, _ = built_fixtures
    fixture = fixture_dir / "nulls_duplicates_mixed.csv"
    catalog = ExecutionCatalog(
        dataset_id=DATASET_ID,
        internal_table_name=TABLE,
        fields=(
            ExecutionField("order_id", "c_0", "text", 0),
            ExecutionField("order_date", "c_1", "date", 1),
            ExecutionField("category_code", "c_2", "text", 2),
            ExecutionField("quantity", "c_3", "integer", 3),
            ExecutionField("amount", "c_4", "real", 4),
            ExecutionField("note", "c_5", "text", 5),
        ),
    )
    intent = _intent(measure=measure)
    plan = build_query(intent, catalog)

    conn = _load_fixture_into_sqlite(fixture, catalog)
    row = conn.execute(plan.data_sql, plan.data_params).fetchone()
    conn.close()
    produced = row[0]

    # 独立计算器：构造与 RAW-006/007/008 等价的 case
    agg = measure["aggregation"]
    field = measure["field_id"]
    oracle_case = {
        "fixture": "nulls_duplicates_mixed.csv",
        "query": {"aggregation": agg, "field": field},
    }
    oracle = calculate(oracle_case, fixture_dir)
    expected = oracle.rows[0][expected_col]

    # 金额统一保留两位小数字符串对比
    if agg == "sum":
        assert f"{float(produced):.2f}" == expected, f"{case_id} sum 不一致: produced={produced} expected={expected}"
    else:
        assert int(produced) == int(expected), f"{case_id} 不一致: produced={produced} expected={expected}"


# ---------- DP-006 limit 传递回归测试 ----------


class TestLimitPropagation:
    """验证 intent.limit 正确传递到 SQL LIMIT 与 QueryPlan.probe_limit。"""

    def test_limit_none_uses_probe_limit_501(self):
        """limit=None 时保持原有 501 行探测机制。"""
        plan = build_query(_intent(limit=None), _catalog())
        assert plan.data_sql.endswith("LIMIT 501")
        assert plan.probe_limit == 501

    def test_limit_1_uses_probe_2(self):
        """limit=1 时 SQL 用 LIMIT 2（1+1 探测行）。"""
        plan = build_query(_intent(limit=1), _catalog())
        assert plan.data_sql.endswith("LIMIT 2")
        assert plan.probe_limit == 2

    def test_limit_3_uses_probe_4(self):
        """limit=3 时 SQL 用 LIMIT 4（3+1 探测行）。"""
        plan = build_query(_intent(limit=3), _catalog())
        assert plan.data_sql.endswith("LIMIT 4")
        assert plan.probe_limit == 4

    def test_limit_10_uses_probe_11(self):
        plan = build_query(_intent(limit=10), _catalog())
        assert plan.data_sql.endswith("LIMIT 11")
        assert plan.probe_limit == 11

    def test_limit_500_uses_probe_501(self):
        """limit=500 时 SQL 用 LIMIT 501（min(501, 501)）。"""
        plan = build_query(_intent(limit=500), _catalog())
        assert plan.data_sql.endswith("LIMIT 501")
        assert plan.probe_limit == 501

    def test_limit_capped_at_probe_limit(self):
        """limit+1 超过 PROBE_LIMIT 时取 PROBE_LIMIT。"""
        # limit=500 → min(501, 501) = 501
        plan = build_query(_intent(limit=500), _catalog())
        assert plan.probe_limit <= 501

    def test_limit_invalid_zero_rejected(self):
        """limit=0 由 Pydantic Schema 层拒绝（ge=1）。"""
        with pytest.raises(Exception):
            _intent(limit=0)

    def test_limit_invalid_negative_rejected(self):
        """limit=-1 由 Pydantic Schema 层拒绝。"""
        with pytest.raises(Exception):
            _intent(limit=-1)

    def test_limit_invalid_1001_rejected(self):
        """limit=1001 超过 MAX_LIMIT=500，由 Schema 层拒绝。"""
        with pytest.raises(Exception):
            _intent(limit=1001)

    def test_limit_does_not_affect_count_sql(self):
        """count_sql（精确总数）不受 limit 影响。"""
        plan_no_limit = build_query(_intent(limit=None), _catalog())
        plan_limit = build_query(_intent(limit=3), _catalog())
        assert plan_no_limit.count_sql == plan_limit.count_sql

# ---------- DEC-20261210-79 选项 A：rows 明细按 dimensions 裁剪结果显示列 ----------


def test_rows_measure_with_dimensions_selects_only_those_columns_in_order():
    """rows 明细带显示列（dimensions 非空）→ 只选点名字段，顺序与 dimensions 一致。"""
    plan = build_query(
        _intent(
            measure={"kind": "rows"},
            dimensions=[{"field_id": "amount"}, {"field_id": "order_id"}],
        ),
        _catalog(),
    )
    names = [c.name for c in plan.output_columns]
    assert names == ["amount", "order_id"]
    assert '"c_4" AS "amount"' in plan.data_sql
    assert '"c_0" AS "order_id"' in plan.data_sql
    # 未点名列不得出现在 SELECT 列表
    assert '"c_2"' not in plan.data_sql  # category_code
    assert '"c_5"' not in plan.data_sql  # status


def test_rows_measure_empty_dimensions_keeps_all_columns():
    """rows 明细无显示列（dimensions=[]）→ 保持全列（空显示列=展示全部字段）。"""
    plan = build_query(_intent(measure={"kind": "rows"}), _catalog())
    assert len(plan.output_columns) == len(_catalog().fields)


def test_rows_measure_join_with_dimensions_selects_only_those_columns():
    """跨表 rows 明细带显示列 → 只选点名字段（跨表补列语义不变，列裁剪同口径）。"""
    from datapilot.domain.query.query_plan import ExecutionJoin

    orders = ExecutionCatalog(
        dataset_id="orders",
        internal_table_name="ds_" + "a" * 32,
        fields=(
            ExecutionField("order_id", "c_0", "text", 0),
            ExecutionField("amount", "c_2", "real", 2),
        ),
    )
    items = ExecutionCatalog(
        dataset_id="items",
        internal_table_name="ds_" + "b" * 32,
        fields=(
            ExecutionField("item_id", "c_0", "text", 0),
            ExecutionField("price", "c_2", "real", 2),
        ),
    )
    declared = (
        ExecutionJoin(
            relation_id="rel1",
            left_table="ds_" + "a" * 32,
            left_column="c_0",
            right_table="ds_" + "b" * 32,
            right_column="c_0",
            join_type="LEFT",
        ),
    )
    plan = build_query(
        _intent(
            measure={"kind": "rows"},
            dimensions=[{"field_id": "price"}, {"field_id": "amount"}],
            dataset_refs=["orders", "items"],
            relation_refs=["rel1"],
        ),
        orders,
        catalogs=[orders, items],
        declared_joins=declared,
    )
    names = [c.name for c in plan.output_columns]
    assert names == ["price", "amount"]
    assert '"item_id"' not in plan.data_sql
