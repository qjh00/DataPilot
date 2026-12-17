"""DP-135：已声明 JOIN 的趋势计划与防膨胀边界。"""

from __future__ import annotations

import sqlite3

import pytest

from datapilot.domain.query.query_plan import (
    ExecutionCatalog,
    ExecutionField,
    ExecutionJoin,
    QueryPolicyViolation,
)
from datapilot.domain.schemas.analysis_intent import AnalysisIntent
from datapilot.services.query_builder import build_query
from datapilot.services.query_policy import validate_plan

T_ORDERS = "ds_" + "a" * 32
T_ITEMS = "ds_" + "b" * 32


def _orders() -> ExecutionCatalog:
    return ExecutionCatalog(
        "orders",
        T_ORDERS,
        (
            ExecutionField("order_id", "c_0", "text", 0),
            ExecutionField("trade_date", "c_1", "date", 1),
            ExecutionField("amount", "c_2", "real", 2),
        ),
    )


def _items() -> ExecutionCatalog:
    return ExecutionCatalog(
        "items",
        T_ITEMS,
        (
            ExecutionField("item_id", "c_0", "text", 0),
            ExecutionField("item_order_key", "c_1", "text", 1),
        ),
    )


JOIN = ExecutionJoin("rel1", T_ORDERS, "c_0", T_ITEMS, "c_1", "LEFT")


def _intent(aggregation="count") -> AnalysisIntent:
    return AnalysisIntent.model_validate(
        {
            "dataset_id": "orders",
            "dataset_refs": ["orders", "items"],
            "relation_refs": ["rel1"],
            "measure": {
                "kind": "field",
                "field_id": "order_id" if aggregation == "count" else "amount",
                "aggregation": aggregation,
            },
            "dimensions": [{"field_id": "trade_date", "grain": "month"}],
        }
    )


def test_join_count_trend_passes_policy_and_does_not_double_count():
    orders, items = _orders(), _items()
    intent = _intent()
    plan = build_query(intent, orders, catalogs=(items,), declared_joins=(JOIN,))
    validate_plan(plan, orders, catalogs=(items,), declared_joins=(JOIN,))
    assert plan.output_columns[0].semantic == "time_period"

    connection = sqlite3.connect(":memory:")
    connection.execute(f'CREATE TABLE "{T_ORDERS}" (c_0 TEXT, c_1 TEXT, c_2 TEXT)')
    connection.execute(f'CREATE TABLE "{T_ITEMS}" (c_0 TEXT, c_1 TEXT)')
    connection.executemany(
        f'INSERT INTO "{T_ORDERS}" VALUES (?, ?, ?)',
        [
            ("o1", "2026-01-05", "10"),
            ("o2", "2026-01-06", "20"),
            ("o3", "2026-02-30", "30"),
        ],
    )
    connection.executemany(
        f'INSERT INTO "{T_ITEMS}" VALUES (?, ?)',
        [("i1", "o1"), ("i2", "o1"), ("i3", "o2")],
    )
    rows = connection.execute(plan.data_sql, plan.data_params).fetchall()
    assert rows == [("2026-01", 2)]
    assert connection.execute(plan.count_sql, plan.count_params).fetchone()[0] == 2
    connection.close()


@pytest.mark.parametrize("aggregation", ["sum", "avg"])
def test_join_non_additive_risk_aggregations_explicitly_rejected(aggregation):
    orders, items = _orders(), _items()
    with pytest.raises(QueryPolicyViolation, match="暂不支持") as exc:
        build_query(_intent(aggregation), orders, catalogs=(items,), declared_joins=(JOIN,))
    assert exc.value.code == "JOIN_NOT_SUPPORTED"


def test_501_synthetic_months_truncate_to_earliest_500(tmp_path):
    from datapilot.services.result_service import build_result_view

    orders = _orders()
    plan = build_query(
        AnalysisIntent.model_validate({
            "dataset_id": "orders",
            "measure": {"kind": "field", "field_id": "amount", "aggregation": "sum"},
            "dimensions": [{"field_id": "trade_date", "grain": "month"}],
        }),
        orders,
    )
    connection = sqlite3.connect(":memory:")
    connection.execute(f'CREATE TABLE "{T_ORDERS}" (c_0 TEXT, c_1 TEXT, c_2 TEXT)')
    for index in range(501):
        year, month0 = divmod(index, 12)
        day = f"{2000 + year:04d}-{month0 + 1:02d}-15"
        connection.execute(
            f'INSERT INTO "{T_ORDERS}" VALUES (?, ?, ?)',
            (f"o{index}", day, "1"),
        )
    raw_rows = connection.execute(plan.data_sql, plan.data_params).fetchall()
    assert len(raw_rows) == 501
    assert raw_rows[0][0] == "2000-01"
    assert raw_rows[-1][0] == "2041-09"
    view = build_result_view(
        plan.output_columns, raw_rows,
        total_row_count=501, max_result_rows=500, elapsed_ms=1,
    )
    assert view.row_count == 500
    assert view.truncated is True
    assert view.rows[0][0] == "2000-01"
    assert view.rows[-1][0] == "2041-08"
    connection.close()
