"""DP-055 QueryPolicy JOIN 白名单安全测试（TDD 先红后绿，零 API）。

TDD 依据：specs/18-v1.2-specdd.md DP-055（TC-055-11～17）、TV-15、架构 §17.4。
等价变体（方向交换/别名/大小写）不误拒；结构性超能力（非等值/多谓词/缺 ON/
子查询/类型/数量）报 JOIN_NOT_SUPPORTED；等值但未匹配声明报 JOIN_NOT_DECLARED。
"""
from __future__ import annotations

import dataclasses

import pytest

from datapilot.domain.query.query_plan import (
    ExecutionCatalog,
    ExecutionField,
    ExecutionJoin,
    QueryPolicyViolation,
)
from datapilot.services.query_policy import validate_plan, validate_sql

T_ORDERS = "ds_" + "a" * 32
T_ITEMS = "ds_" + "b" * 32
T_REFUNDS = "ds_" + "c" * 32
T_EXTRA = "ds_" + "d" * 32


def _orders_catalog() -> ExecutionCatalog:
    return ExecutionCatalog(
        dataset_id="orders",
        internal_table_name=T_ORDERS,
        fields=(
            ExecutionField("order_id", "c_0", "text", 0),
            ExecutionField("trade_date", "c_1", "date", 1),
            ExecutionField("amount", "c_2", "real", 2),
        ),
    )


def _items_catalog() -> ExecutionCatalog:
    return ExecutionCatalog(
        dataset_id="items",
        internal_table_name=T_ITEMS,
        fields=(
            ExecutionField("item_id", "c_0", "text", 0),
            ExecutionField("order_id", "c_1", "text", 1),
            ExecutionField("price", "c_2", "real", 2),
        ),
    )


CATALOGS = [_orders_catalog(), _items_catalog()]

DECLARED = (
    ExecutionJoin(
        relation_id="rel1",
        left_table=T_ORDERS,
        left_column="c_0",
        right_table=T_ITEMS,
        right_column="c_1",
        join_type="LEFT",
    ),
)

_ON_OK = f'ON "{T_ORDERS}"."c_0" = "{T_ITEMS}"."c_1"'
_BASE = (
    f'SELECT "{T_ORDERS}"."c_2" AS "amount" '
    f'FROM "{T_ORDERS}" LEFT JOIN "{T_ITEMS}" {_ON_OK}'
)


def _check(sql: str, declared=DECLARED, catalogs=None, code: str | None = None):
    if code is None:
        validate_sql(sql, _orders_catalog(), catalogs=catalogs or CATALOGS,
                     declared_joins=declared)
    else:
        with pytest.raises(QueryPolicyViolation) as exc:
            validate_sql(sql, _orders_catalog(), catalogs=catalogs or CATALOGS,
                         declared_joins=declared)
        assert exc.value.code == code, (
            f"期望 {code}，实际 {exc.value.code}: {exc.value}"
        )


# ---------- TC-055-11：等价变体不误拒 ----------


def test_valid_join_passes():
    _check(_BASE)


def test_direction_swapped_on_passes():
    sql = (
        f'SELECT "{T_ORDERS}"."c_2" AS "amount" FROM "{T_ORDERS}" '
        f'LEFT JOIN "{T_ITEMS}" ON "{T_ITEMS}"."c_1" = "{T_ORDERS}"."c_0"'
    )
    _check(sql)


def test_aliased_tables_pass():
    sql = (
        f'SELECT a."c_2" AS "amount" FROM "{T_ORDERS}" AS a '
        f'LEFT JOIN "{T_ITEMS}" AS b ON a."c_0" = b."c_1"'
    )
    _check(sql)


def test_case_variation_passes():
    sql = (
        f'SELECT {T_ORDERS.upper()}."c_2" AS amount FROM {T_ORDERS.upper()} '
        f'LEFT JOIN {T_ITEMS.upper()} '
        f'ON {T_ORDERS.upper()}.c_0 = {T_ITEMS.upper()}.c_1'
    )
    _check(sql)


def test_inner_join_without_kind_keyword_passes():
    declared_inner = (
        ExecutionJoin("rel1", T_ORDERS, "c_0", T_ITEMS, "c_1", "INNER"),
    )
    sql = (
        f'SELECT "{T_ORDERS}"."c_2" AS "amount" FROM "{T_ORDERS}" '
        f'JOIN "{T_ITEMS}" {_ON_OK}'
    )
    _check(sql, declared=declared_inner)


def test_join_type_mismatch_with_declaration_rejected():
    """声明 INNER 但 SQL 写 LEFT → 与声明不等价，拒绝。"""
    declared_inner = (
        ExecutionJoin("rel1", T_ORDERS, "c_0", T_ITEMS, "c_1", "INNER"),
    )
    _check(_BASE, declared=declared_inner, code="JOIN_NOT_DECLARED")


# ---------- TC-055-12：结构性超能力 → JOIN_NOT_SUPPORTED ----------


def test_non_equi_on_rejected():
    sql = (
        f'SELECT "{T_ORDERS}"."c_2" FROM "{T_ORDERS}" LEFT JOIN "{T_ITEMS}" '
        f'ON "{T_ORDERS}"."c_0" > "{T_ITEMS}"."c_1"'
    )
    _check(sql, code="JOIN_NOT_SUPPORTED")


def test_multi_predicate_on_rejected():
    sql = (
        f'SELECT "{T_ORDERS}"."c_2" FROM "{T_ORDERS}" LEFT JOIN "{T_ITEMS}" '
        f'ON "{T_ORDERS}"."c_0" = "{T_ITEMS}"."c_1" '
        f'AND "{T_ORDERS}"."c_2" = "{T_ITEMS}"."c_2"'
    )
    _check(sql, code="JOIN_NOT_SUPPORTED")


def test_missing_on_cross_join_rejected():
    sql = (
        f'SELECT "{T_ORDERS}"."c_2" FROM "{T_ORDERS}" '
        f'CROSS JOIN "{T_ITEMS}"'
    )
    _check(sql, code="JOIN_NOT_SUPPORTED")


def test_too_many_joins_rejected():
    declared3 = (
        ExecutionJoin("r1", T_ORDERS, "c_0", T_ITEMS, "c_1", "LEFT"),
        ExecutionJoin("r2", T_ITEMS, "c_0", T_REFUNDS, "c_1", "LEFT"),
        ExecutionJoin("r3", T_REFUNDS, "c_0", T_EXTRA, "c_1", "LEFT"),
    )
    sql = (
        f'SELECT "{T_ORDERS}"."c_2" FROM "{T_ORDERS}" '
        f'LEFT JOIN "{T_ITEMS}" ON "{T_ORDERS}"."c_0" = "{T_ITEMS}"."c_1" '
        f'LEFT JOIN "{T_REFUNDS}" ON "{T_ITEMS}"."c_0" = "{T_REFUNDS}"."c_1" '
        f'LEFT JOIN "{T_EXTRA}" ON "{T_REFUNDS}"."c_0" = "{T_EXTRA}"."c_1"'
    )
    _check(sql, declared=declared3, code="JOIN_NOT_SUPPORTED")


def test_right_join_kind_rejected():
    sql = (
        f'SELECT "{T_ORDERS}"."c_2" FROM "{T_ORDERS}" '
        f'RIGHT JOIN "{T_ITEMS}" {_ON_OK}'
    )
    _check(sql, code="JOIN_NOT_SUPPORTED")


# ---------- TC-055-13：等值但未匹配声明 → JOIN_NOT_DECLARED ----------


def test_undeclared_triple_rejected():
    sql = (
        f'SELECT "{T_ORDERS}"."c_2" FROM "{T_ORDERS}" '
        f'LEFT JOIN "{T_ITEMS}" ON "{T_ORDERS}"."c_1" = "{T_ITEMS}"."c_1"'
    )
    _check(sql, code="JOIN_NOT_DECLARED")


def test_undeclared_table_rejected():
    sql = (
        f'SELECT "{T_ORDERS}"."c_2" FROM "{T_ORDERS}" '
        f'LEFT JOIN "{T_REFUNDS}" ON "{T_ORDERS}"."c_0" = "{T_REFUNDS}"."c_1"'
    )
    _check(sql, code="JOIN_NOT_DECLARED")


# ---------- TC-055-15：子查询 JOIN → JOIN_NOT_SUPPORTED ----------


def test_join_inside_subquery_rejected():
    sql = (
        f'SELECT "c_0" FROM (SELECT "{T_ORDERS}"."c_0" FROM "{T_ORDERS}" '
        f'JOIN "{T_ITEMS}" {_ON_OK})'
    )
    _check(sql, code="JOIN_NOT_SUPPORTED")


def test_scalar_subquery_in_where_still_allowed():
    # 相对时间既有形态：WHERE 内标量子查询（无 JOIN）不受新规则影响
    sql = (
        f'SELECT "{T_ORDERS}"."c_2" FROM "{T_ORDERS}" '
        f'WHERE "{T_ORDERS}"."c_1" >= '
        f'(SELECT MAX("c_1") FROM "{T_ORDERS}")'
    )
    _check(sql, declared=())


# ---------- TC-055-16：列归属与 rowid ----------


def test_primary_rowid_allowed_for_dedup_count():
    sql = (
        f'SELECT COUNT(DISTINCT "{T_ORDERS}".rowid) FROM "{T_ORDERS}" '
        f'LEFT JOIN "{T_ITEMS}" {_ON_OK}'
    )
    _check(sql)


def test_joined_table_rowid_rejected():
    sql = (
        f'SELECT COUNT(DISTINCT "{T_ITEMS}".rowid) FROM "{T_ORDERS}" '
        f'LEFT JOIN "{T_ITEMS}" {_ON_OK}'
    )
    with pytest.raises(QueryPolicyViolation):
        validate_sql(sql, _orders_catalog(), catalogs=CATALOGS,
                     declared_joins=DECLARED)


def test_column_of_unknown_table_alias_rejected():
    sql = (
        f'SELECT "nope"."c_2" FROM "{T_ORDERS}" '
        f'LEFT JOIN "{T_ITEMS}" {_ON_OK}'
    )
    with pytest.raises(QueryPolicyViolation):
        validate_sql(sql, _orders_catalog(), catalogs=CATALOGS,
                     declared_joins=DECLARED)


# ---------- TC-055-17：无声明夹带 JOIN ----------


def test_join_without_any_declaration_rejected():
    sql = (
        f'SELECT "{T_ORDERS}"."c_2" FROM "{T_ORDERS}" '
        f'LEFT JOIN "{T_ITEMS}" {_ON_OK}'
    )
    _check(sql, declared=(), code="JOIN_NOT_DECLARED")


# ---------- validate_plan：独立重解析，不信任 plan.joins ----------


def test_validate_plan_passes_builder_output():
    from datapilot.domain.schemas.analysis_intent import AnalysisIntent
    from datapilot.services.join_resolver import resolve_execution_joins
    from datapilot.services.query_builder import build_query

    scope = _scope()
    joins = resolve_execution_joins(
        scope, CATALOGS, ["rel1"]
    )
    intent = AnalysisIntent.model_validate(
        {
            "schema_version": "1.0",
            "dataset_id": "orders",
            "measure": {"kind": "field", "field_id": "amount", "aggregation": "sum"},
            "dataset_refs": ["items"],
            "relation_refs": ["rel1"],
        }
    )
    plan = build_query(intent, _orders_catalog(), catalogs=CATALOGS,
                       declared_joins=joins)
    validate_plan(plan, _orders_catalog(), catalogs=CATALOGS,
                  declared_joins=joins)


def test_validate_plan_rejects_tampered_sql_despite_plan_joins():
    """plan.joins 声称合法不作数：SQL 里的 JOIN 必须独立通过声明比对。"""
    from datapilot.domain.schemas.analysis_intent import AnalysisIntent
    from datapilot.services.join_resolver import resolve_execution_joins
    from datapilot.services.query_builder import build_query

    scope = _scope()
    joins = resolve_execution_joins(scope, CATALOGS, ["rel1"])
    intent = AnalysisIntent.model_validate(
        {
            "schema_version": "1.0",
            "dataset_id": "orders",
            "measure": {"kind": "field", "field_id": "amount", "aggregation": "sum"},
            "dataset_refs": ["items"],
            "relation_refs": ["rel1"],
        }
    )
    plan = build_query(intent, _orders_catalog(), catalogs=CATALOGS,
                       declared_joins=joins)
    tampered = dataclasses.replace(
        plan,
        data_sql=(
            f'SELECT "{T_ORDERS}"."c_2" FROM "{T_ORDERS}" '
            f'LEFT JOIN "{T_ITEMS}" ON "{T_ORDERS}"."c_1" = "{T_ITEMS}"."c_1"'
        ),
    )
    with pytest.raises(QueryPolicyViolation) as exc:
        validate_plan(tampered, _orders_catalog(), catalogs=CATALOGS,
                      declared_joins=joins)
    assert exc.value.code == "JOIN_NOT_DECLARED"


def _scope():
    from datapilot.domain.catalog import QueryScope, RelationScope

    return QueryScope(
        primary_dataset_id="orders",
        dataset_ids=frozenset({"orders", "items"}),
        relations=(
            RelationScope(
                id="rel1",
                left_dataset_id="orders",
                right_dataset_id="items",
                left_field_id="order_id",
                right_field_id="order_id",
                join_type="LEFT",
            ),
        ),
    )
