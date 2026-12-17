"""DP-055 受控 JOIN 编译测试（TDD 先红后绿，零 API）。

TDD 依据：specs/18-v1.2-specdd.md DP-055（TC-055-01～10）、TV-14。
标准答案由测试侧独立计算器（Python 嵌套循环，tests/unit 内实现）给出，
不使用被测系统的 QueryBuilder / SQL 生成对照结果（不自证）。
"""
from __future__ import annotations

import sqlite3

import pytest

from datapilot.domain.catalog import QueryScope, RelationScope
from datapilot.domain.query.query_plan import (
    ExecutionCatalog,
    ExecutionField,
    ExecutionJoin,
    QueryBuildError,
    QueryPolicyViolation,
)
from datapilot.domain.schemas.analysis_intent import AnalysisIntent
from datapilot.services.join_resolver import resolve_execution_joins
from datapilot.services.query_builder import build_query

T_ORDERS = "ds_" + "a" * 32
T_ITEMS = "ds_" + "b" * 32
T_REFUNDS = "ds_" + "c" * 32

# 固定夹具（固定内容、固定顺序、无随机变量）
ORDERS = [
    ("o1", "2026-01-01", 10.0),
    ("o2", "2026-01-01", 20.0),
    ("o3", "2026-01-02", 30.0),
]
ITEMS = [
    ("i1", "o1", 4.0),
    ("i2", "o1", 6.0),
    ("i3", "o2", 20.0),
]
REFUNDS = [
    ("f1", "i1", 1.0),
    ("f2", "i3", 2.0),
]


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


def _refunds_catalog() -> ExecutionCatalog:
    return ExecutionCatalog(
        dataset_id="refunds",
        internal_table_name=T_REFUNDS,
        fields=(
            ExecutionField("refund_id", "c_0", "text", 0),
            ExecutionField("item_id", "c_1", "text", 1),
            ExecutionField("refund_amount", "c_2", "real", 2),
        ),
    )


def _relation(rel_id: str, left_ds: str, left_f: str, right_ds: str, right_f: str,
              join_type: str = "LEFT") -> RelationScope:
    return RelationScope(
        id=rel_id,
        left_dataset_id=left_ds,
        right_dataset_id=right_ds,
        left_field_id=left_f,
        right_field_id=right_f,
        join_type=join_type,
    )


R_OI = _relation("rel-orders-items", "orders", "order_id", "items", "order_id")
R_IR = _relation("rel-items-refunds", "items", "item_id", "refunds", "item_id")

SCOPE2 = QueryScope(
    primary_dataset_id="orders",
    dataset_ids=frozenset({"orders", "items"}),
    relations=(R_OI,),
)
SCOPE3 = QueryScope(
    primary_dataset_id="orders",
    dataset_ids=frozenset({"orders", "items", "refunds"}),
    relations=(R_OI, R_IR),
)


def _catalogs2():
    return [_orders_catalog(), _items_catalog()]


def _catalogs3():
    return [_orders_catalog(), _items_catalog(), _refunds_catalog()]


def _intent(**kwargs) -> AnalysisIntent:
    base = {
        "schema_version": "1.0",
        "dataset_id": "orders",
        "measure": {"kind": "rows"},
    }
    base.update(kwargs)
    return AnalysisIntent.model_validate(base)


def _seed(conn: sqlite3.Connection) -> None:
    conn.execute(f'CREATE TABLE "{T_ORDERS}" (c_0 TEXT, c_1 TEXT, c_2 REAL)')
    conn.execute(f'CREATE TABLE "{T_ITEMS}" (c_0 TEXT, c_1 TEXT, c_2 REAL)')
    conn.execute(f'CREATE TABLE "{T_REFUNDS}" (c_0 TEXT, c_1 TEXT, c_2 REAL)')
    conn.executemany(f'INSERT INTO "{T_ORDERS}" VALUES (?, ?, ?)', ORDERS)
    conn.executemany(f'INSERT INTO "{T_ITEMS}" VALUES (?, ?, ?)', ITEMS)
    conn.executemany(f'INSERT INTO "{T_REFUNDS}" VALUES (?, ?, ?)', REFUNDS)


# ---------- 独立计算器（测试侧 Python 实现，不使用被测代码/SQL） ----------


def _oracle_left_join(l_rows, r_rows, l_idx: int, r_idx: int):
    """独立等值 LEFT JOIN：返回 (左行, 右行或 None 填充) 对列表。"""
    out = []
    for l in l_rows:
        matches = [r for r in r_rows if r[r_idx] == l[l_idx]]
        if matches:
            out.extend((l, m) for m in matches)
        else:
            out.append((l, (None,) * len(r_rows[0])))
    return out


def _oracle_inner_join(l_rows, r_rows, l_idx: int, r_idx: int):
    out = []
    for l in l_rows:
        for r in r_rows:
            if r[r_idx] == l[l_idx]:
                out.append((l, r))
    return out


def _oracle_count_distinct_primary(pairs) -> int:
    return len({l[0] for l, _ in pairs})


def _oracle_count_non_null(pairs, pick) -> int:
    """count 聚合口径：主表行去重 + 字段非空。pick(left, right) 取被计数字段值。"""
    seen = set()
    for l, r in pairs:
        if pick(l, r) is not None:
            seen.add(l[0])
    return len(seen)


# ---------- TC-055-01～03：关联解析 ----------


def test_resolve_execution_joins_maps_internal_identifiers():
    """TC-055-01：声明 → 内部标识符三元组。"""
    joins = resolve_execution_joins(
        SCOPE2, _catalogs2(), ["rel-orders-items"]
    )
    assert joins == (
        ExecutionJoin(
            relation_id="rel-orders-items",
            left_table=T_ORDERS,
            left_column="c_0",
            right_table=T_ITEMS,
            right_column="c_1",
            join_type="LEFT",
        ),
    )


def test_resolve_three_table_chain_bfs_order():
    """TC-055-01：3 表链按 BFS（主表出发）确定顺序。"""
    joins = resolve_execution_joins(
        SCOPE3, _catalogs3(), ["rel-orders-items", "rel-items-refunds"]
    )
    assert [j.relation_id for j in joins] == [
        "rel-orders-items",
        "rel-items-refunds",
    ]


def test_resolve_rejects_field_not_in_endpoint_catalog():
    """TC-055-02：关联端点字段不在对应执行目录。"""
    bad = _relation("rel-bad", "orders", "no_such_field", "items", "order_id")
    scope = QueryScope(
        primary_dataset_id="orders",
        dataset_ids=frozenset({"orders", "items"}),
        relations=(bad,),
    )
    with pytest.raises(QueryBuildError):
        resolve_execution_joins(scope, _catalogs2(), ["rel-bad"])


def test_resolve_rejects_disconnected_relation():
    """TC-055-03：关联链断裂（未连接主表）→ JOIN_NOT_DECLARED。"""
    with pytest.raises(QueryPolicyViolation) as exc:
        resolve_execution_joins(
            SCOPE3, _catalogs3(), ["rel-items-refunds"]
        )
    assert exc.value.code == "JOIN_NOT_DECLARED"


# ---------- TC-055-04：单数据集零回归 ----------


def test_single_dataset_path_unchanged():
    intent = _intent(measure={"kind": "field", "field_id": "amount", "aggregation": "sum"})
    plan = build_query(intent, _orders_catalog())
    assert plan.joins == ()
    assert "JOIN" not in plan.data_sql.upper()
    assert "JOIN" not in plan.count_sql.upper()
    assert "COUNT(DISTINCT" not in plan.count_sql.upper()


# ---------- TC-055-05～06：JOIN 编译 + 真实执行 vs 独立计算器 ----------


def test_left_join_rows_match_oracle():
    """TC-055-05：LEFT 2 表 rows 行集与独立计算器 100% 一致。"""
    joins = resolve_execution_joins(SCOPE2, _catalogs2(), ["rel-orders-items"])
    intent = _intent(
        dataset_refs=["items"],
        relation_refs=["rel-orders-items"],
    )
    plan = build_query(
        intent, _orders_catalog(), catalogs=_catalogs2(), declared_joins=joins
    )
    assert len(plan.joins) == 1
    conn = sqlite3.connect(":memory:")
    _seed(conn)
    rows = conn.execute(plan.data_sql, plan.data_params).fetchall()

    pairs = _oracle_left_join(ORDERS, ITEMS, 0, 1)
    # 列序：主表全部列 + 关联表全部列（order_id 跨数据集同名 → 双侧限定别名）
    expected = sorted(
        (l[0], l[1], l[2], r[0], r[1], r[2]) for l, r in pairs
    )
    assert sorted(rows) == expected
    names = [c.name for c in plan.output_columns]
    assert names == [
        "orders.order_id", "trade_date", "amount",
        "item_id", "items.order_id", "price",
    ]


def test_inner_join_three_table_chain_match_oracle():
    """TC-055-06：INNER 3 表链编译 + 执行与独立计算器一致。"""
    r_ir_inner = _relation(
        "rel-items-refunds", "items", "item_id", "refunds", "item_id", "INNER"
    )
    scope = QueryScope(
        primary_dataset_id="orders",
        dataset_ids=frozenset({"orders", "items", "refunds"}),
        relations=(R_OI, r_ir_inner),
    )
    joins = resolve_execution_joins(
        scope, _catalogs3(), ["rel-orders-items", "rel-items-refunds"]
    )
    intent = _intent(
        dataset_refs=["items", "refunds"],
        relation_refs=["rel-orders-items", "rel-items-refunds"],
    )
    plan = build_query(
        intent, _orders_catalog(), catalogs=_catalogs3(), declared_joins=joins
    )
    conn = sqlite3.connect(":memory:")
    _seed(conn)
    rows = conn.execute(plan.data_sql, plan.data_params).fetchall()

    # 独立计算器：先 LEFT 链（r1=LEFT），再 INNER r2
    stage1 = _oracle_left_join(ORDERS, ITEMS, 0, 1)
    pairs = []
    for l, r in stage1:
        if r[0] is None:
            continue
        for f in REFUNDS:
            if f[1] == r[0]:
                pairs.append((l, r, f))
    expected = sorted(
        (l[0], l[1], l[2], r[0], r[1], r[2], f[0], f[1], f[2])
        for l, r, f in pairs
    )
    assert sorted(rows) == expected
    assert len(rows) == 2  # (o1,i1,f1) (o2,i3,f2)


# ---------- TC-055-07～09：fan-out 去重计数与跨表聚合 ----------


def test_count_sql_dedups_primary_rows_under_fanout():
    """TC-055-07：一对多扇出行集放大，count_sql 恒为主表行数。"""
    joins = resolve_execution_joins(SCOPE2, _catalogs2(), ["rel-orders-items"])
    intent = _intent(
        dataset_refs=["items"], relation_refs=["rel-orders-items"]
    )
    plan = build_query(
        intent, _orders_catalog(), catalogs=_catalogs2(), declared_joins=joins
    )
    conn = sqlite3.connect(":memory:")
    _seed(conn)
    rows = conn.execute(plan.data_sql, plan.data_params).fetchall()
    total = conn.execute(plan.count_sql, plan.count_params).fetchone()[0]

    pairs = _oracle_left_join(ORDERS, ITEMS, 0, 1)
    assert len(rows) == len(pairs) == 4  # o1 扇出 2 行
    assert len(rows) > _oracle_count_distinct_primary(pairs)  # fan-out 证据
    assert total == _oracle_count_distinct_primary(pairs) == 3


def test_count_aggregation_dedups_primary_rows():
    """TC-055-08："有多少条"count 聚合按主表去重（含非空口径）。"""
    joins = resolve_execution_joins(SCOPE2, _catalogs2(), ["rel-orders-items"])
    conn = sqlite3.connect(":memory:")
    _seed(conn)
    pairs = _oracle_left_join(ORDERS, ITEMS, 0, 1)

    # count(主表字段)：主表行去重 + 非空
    intent = _intent(
        dataset_refs=["items"],
        relation_refs=["rel-orders-items"],
        measure={"kind": "field", "field_id": "amount", "aggregation": "count"},
    )
    plan = build_query(
        intent, _orders_catalog(), catalogs=_catalogs2(), declared_joins=joins
    )
    got = conn.execute(plan.data_sql, plan.data_params).fetchone()[0]
    assert got == _oracle_count_non_null(pairs, lambda l, r: l[2]) == 3

    # count(关联表字段)：扇出不膨胀（o1 的 i1/i2 都非空，只算 1 个主表行）
    intent2 = _intent(
        dataset_refs=["items"],
        relation_refs=["rel-orders-items"],
        measure={"kind": "field", "field_id": "price", "aggregation": "count"},
    )
    plan2 = build_query(
        intent2, _orders_catalog(), catalogs=_catalogs2(), declared_joins=joins
    )
    got2 = conn.execute(plan2.data_sql, plan2.data_params).fetchone()[0]
    assert got2 == _oracle_count_non_null(pairs, lambda l, r: r[2]) == 2


def test_cross_table_sum_and_numeric_guard():
    """TC-055-09：sum/avg 跨表字段按 JOIN 行集口径 + 数值守卫。"""
    joins = resolve_execution_joins(SCOPE2, _catalogs2(), ["rel-orders-items"])
    intent = _intent(
        dataset_refs=["items"],
        relation_refs=["rel-orders-items"],
        measure={"kind": "field", "field_id": "price", "aggregation": "sum"},
    )
    plan = build_query(
        intent, _orders_catalog(), catalogs=_catalogs2(), declared_joins=joins
    )
    conn = sqlite3.connect(":memory:")
    _seed(conn)
    got = conn.execute(plan.data_sql, plan.data_params).fetchone()[0]
    pairs = _oracle_left_join(ORDERS, ITEMS, 0, 1)
    expected = sum(r[2] for _, r in pairs if r[2] is not None)
    assert got == expected == 30.0

    # 数值守卫：'N/A' 不参与 sum（独立计算器口径）
    conn2 = sqlite3.connect(":memory:")
    conn2.execute(f'CREATE TABLE "{T_ORDERS}" (c_0 TEXT, c_1 TEXT, c_2 REAL)')
    conn2.execute(f'CREATE TABLE "{T_ITEMS}" (c_0 TEXT, c_1 TEXT, c_2 REAL)')
    conn2.execute(f'INSERT INTO "{T_ORDERS}" VALUES (\'o1\', \'2026-01-01\', 10.0)')
    conn2.execute(f'INSERT INTO "{T_ITEMS}" VALUES (\'i1\', \'o1\', 4.0)')
    conn2.execute(f'INSERT INTO "{T_ITEMS}" VALUES (\'i2\', \'o1\', \'N/A\')')
    got2 = conn2.execute(plan.data_sql, plan.data_params).fetchone()[0]
    assert got2 == 4.0


# ---------- TC-055-10：字段解析边界 ----------


def test_unknown_field_rejected():
    joins = resolve_execution_joins(SCOPE2, _catalogs2(), ["rel-orders-items"])
    intent = _intent(
        dataset_refs=["items"],
        relation_refs=["rel-orders-items"],
        measure={"kind": "field", "field_id": "no_such", "aggregation": "sum"},
    )
    with pytest.raises(QueryBuildError):
        build_query(
            intent, _orders_catalog(), catalogs=_catalogs2(), declared_joins=joins
        )


def test_ambiguous_field_across_datasets_rejected():
    """order_id 同名存在于两表 → 归属歧义拒绝（绝不猜归属）。"""
    joins = resolve_execution_joins(SCOPE2, _catalogs2(), ["rel-orders-items"])
    intent = _intent(
        dataset_refs=["items"],
        relation_refs=["rel-orders-items"],
        measure={"kind": "field", "field_id": "amount", "aggregation": "sum"},
        dimensions=[{"field_id": "order_id"}],
    )
    with pytest.raises(QueryBuildError):
        build_query(
            intent, _orders_catalog(), catalogs=_catalogs2(), declared_joins=joins
        )


def test_joined_dataset_requires_declared_joins():
    """dataset_refs 非空但无 declared_joins → 拒绝（不降级猜 JOIN）。"""
    intent = _intent(
        dataset_refs=["items"], relation_refs=["rel-orders-items"]
    )
    with pytest.raises((QueryBuildError, QueryPolicyViolation)):
        build_query(intent, _orders_catalog(), catalogs=_catalogs2())
