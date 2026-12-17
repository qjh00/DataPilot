"""DP-134：相对时间 DATE 的受控 AST 结构校验。

这些测试只构造/编译 SQL，不访问网络或模型。合法计划必须经真实 QueryBuilder
生成；攻击变体直接交给 validate_sql，避免 QueryBuilder 不生成某形态就漏掉策略负例。
"""
from __future__ import annotations

import pytest

from datapilot.domain.query.query_plan import (
    ExecutionCatalog,
    ExecutionField,
    ExecutionJoin,
    QueryPolicyViolation,
)
from datapilot.domain.schemas.analysis_intent import AnalysisIntent
from datapilot.services.query_builder import build_query
from datapilot.services.query_policy import validate_plan, validate_sql

DATASET_ID = "ds_dp134"
T_ORDERS = "ds_" + "a1" * 16
T_ITEMS = "ds_" + "b2" * 16


def _catalog() -> ExecutionCatalog:
    return ExecutionCatalog(
        dataset_id=DATASET_ID,
        internal_table_name=T_ORDERS,
        fields=(
            ExecutionField("order_id", "c_0", "text", 0),
            ExecutionField("amount", "c_1", "real", 1),
            ExecutionField("status", "c_2", "text", 2),
            ExecutionField("trade_date", "c_3", "date", 3),
        ),
    )


def _items_catalog() -> ExecutionCatalog:
    return ExecutionCatalog(
        dataset_id="ds_dp134_items",
        internal_table_name=T_ITEMS,
        fields=(
            ExecutionField("item_id", "c_0", "text", 0),
            ExecutionField("i_order_id", "c_1", "text", 1),
            ExecutionField("price", "c_2", "real", 2),
        ),
    )


def _intent(*, value: int, unit: str, dimension: str | None = None) -> AnalysisIntent:
    dimensions = [] if dimension is None else [{"field_id": dimension}]
    return AnalysisIntent.model_validate(
        {
            "schema_version": "1.0",
            "dataset_id": DATASET_ID,
            "dataset_refs": [],
            "measure": {"kind": "field", "field_id": "amount", "aggregation": "sum"},
            "dimensions": dimensions,
            "time_range": {
                "kind": "relative",
                "field_id": "trade_date",
                "value": value,
                "unit": unit,
                "anchor": "dataset_max_date",
            },
            "filters": [],
            "order_by": [],
            "limit": None,
        }
    )


@pytest.mark.parametrize(
    ("value", "unit", "modifier"),
    [
        (7, "day", "-7 day"),
        (30, "day", "-30 day"),
        (2, "week", "-14 day"),
        (1, "month", "-1 month"),
        (1, "quarter", "-3 month"),
        (1, "year", "-1 year"),
    ],
)
def test_built_relative_data_and_count_plans_pass(value, unit, modifier):
    catalog = _catalog()
    plan = build_query(_intent(value=value, unit=unit), catalog)

    # 修复前：这里因两参数 DATE 被识别为 anonymous 而失败。
    validate_plan(plan, catalog)

    assert plan.data_params == (modifier,)
    assert plan.count_params == (modifier,)
    assert "?" in plan.data_sql and "?" in plan.count_sql
    assert "-7 day" not in plan.data_sql
    assert "-30 day" not in plan.data_sql


def test_join_relative_plan_uses_same_controlled_date_validation():
    orders = _catalog()
    items = _items_catalog()
    declared = (
        ExecutionJoin(
            relation_id="rel_dp134",
            left_table=T_ORDERS,
            left_column="c_0",
            right_table=T_ITEMS,
            right_column="c_1",
            join_type="LEFT",
        ),
    )
    intent = _intent(value=7, unit="day", dimension="item_id")
    intent.dataset_refs = [DATASET_ID, "ds_dp134_items"]
    plan = build_query(
        intent,
        orders,
        catalogs=(items,),
        declared_joins=declared,
    )

    validate_plan(plan, orders, catalogs=(items,), declared_joins=declared)
    assert plan.data_params == ("-7 day",)
    assert plan.count_params == ("-7 day",)


def _predicate(first_arg: str, second_arg: str = "?") -> str:
    return (
        f'date(c_3) >= DATE(({first_arg}), {second_arg}) '
        f'FROM "{T_ORDERS}"'
    )


def _select_with_predicate(first_arg: str, second_arg: str = "?") -> str:
    return f'SELECT c_1 FROM "{T_ORDERS}" WHERE {_predicate(first_arg, second_arg)}'


_OK_MAX_DATE = f'SELECT MAX(DATE(c_3)) FROM "{T_ORDERS}"'


@pytest.mark.parametrize(
    "sql",
    [
        # 其他 Anonymous 不得因 NAME=DATE 之外的原因被放行。
        f"SELECT NOT_A_REAL_FUNCTION(c_1) FROM \"{T_ORDERS}\"",
        # 第二参数必须是绑定占位符，不能内联日期修饰符。
        _select_with_predicate(_OK_MAX_DATE, "'-7 day'"),
        # 恰好两个参数：第三参数拒绝。
        (
            f'SELECT c_1 FROM "{T_ORDERS}" WHERE '
            f'date(c_3) >= DATE(({_OK_MAX_DATE}), ?, \'extra\')'
        ),
        # 第一参数必须是受控标量子查询，不能直接是列。
        f'SELECT c_1 FROM "{T_ORDERS}" WHERE DATE(c_3, ?) >= c_3',
        # Review Cycle 1：exp.Date 可能把 DISTINCT+多参数折叠到 this。
        f'SELECT c_1 FROM "{T_ORDERS}" WHERE DATE(DISTINCT c_3, \'-7 day\') >= c_3',
        f'SELECT c_1 FROM "{T_ORDERS}" WHERE DATE(DISTINCT c_3, ?, \'extra\') >= c_3',
        # 即使首参是合法 MAX 子查询，也不能出现在非锚点比较结构中。
        (
            f'SELECT c_1 FROM "{T_ORDERS}" WHERE '
            f'DATE(({_OK_MAX_DATE}), ?) >= c_3'
        ),
        # 第二参数不能是列/函数/表达式。
        _select_with_predicate(_OK_MAX_DATE, "c_2"),
        # 子查询不得带 WHERE，防止扩大形态。
        _select_with_predicate(
            f'SELECT MAX(DATE(c_3)) FROM "{T_ORDERS}" WHERE c_2 = ?'
        ),
        # 子查询不得带 GROUP BY。
        _select_with_predicate(
            f'SELECT MAX(DATE(c_3)) FROM "{T_ORDERS}" GROUP BY c_2'
        ),
        # 锚点与外层必须是同一时间列，不能借用另一列扩大查询范围。
        (
            f'SELECT c_1 FROM "{T_ORDERS}" WHERE '
            f'date(c_3) >= DATE((SELECT MAX(DATE(c_2)) FROM "{T_ORDERS}"), ?)'
        ),
        # 子查询不得引用未声明表。
        _select_with_predicate(
            f'SELECT MAX(DATE(c_3)) FROM "ds_{"c3" * 16}"'
        ),
        # PIVOT 可能挂在 Table.args 而非 Select.args，必须单独拒绝。
        _select_with_predicate(
            f'SELECT MAX(DATE(c_3)) FROM "{T_ORDERS}" '
            f'PIVOT(SUM(c_1) FOR c_3 IN (1))'
        ),
        # 锚点不得通过外层别名形成相关子查询。
        (
            f'SELECT o.c_1 FROM "{T_ORDERS}" AS o WHERE '
            f'date(o.c_3) >= DATE((SELECT MAX(DATE(o.c_3)) FROM "{T_ORDERS}"), ?)'
        ),
        # Review Cycle 1 咨询项：不得用 main.<table>.<column> 绕过精确表键。
        (
            f'SELECT c_1 FROM "{T_ORDERS}" WHERE '
            f'date(c_3) >= DATE((SELECT MAX(DATE(main."{T_ORDERS}".c_3)) '
            f'FROM "{T_ORDERS}"), ?)'
        ),
        # 子查询不得夹带 JOIN。
        _select_with_predicate(
            f'SELECT MAX(DATE(o.c_3)) FROM "{T_ORDERS}" o '
            f'JOIN "{T_ITEMS}" i ON o.c_0 = i.c_1'
        ),
        # 多语句与写操作继续拒绝。
        f'SELECT c_1 FROM "{T_ORDERS}"; DROP TABLE "{T_ORDERS}"',
        f'DELETE FROM "{T_ORDERS}" WHERE c_1 > 0',
    ],
    ids=[
        "other-anonymous",
        "inline-modifier",
        "third-argument",
        "first-not-subquery",
        "exp-date-distinct-inline",
        "exp-date-distinct-third-arg",
        "anchor-wrong-comparison-shape",
        "second-is-column",
        "anchor-with-where",
        "anchor-with-group-by",
        "anchor-different-column",
        "anchor-undeclared-table",
        "anchor-table-pivot",
        "anchor-correlated-outer-column",
        "anchor-db-qualified-column",
        "anchor-with-join",
        "multiple-statements",
        "write-statement",
    ],
)
def test_uncontrolled_date_and_other_anonymous_forms_remain_rejected(sql):
    with pytest.raises(QueryPolicyViolation):
        validate_sql(sql, _catalog())
