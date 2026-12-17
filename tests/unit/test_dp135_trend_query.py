"""DP-135：单表自然周期 SQL、策略与 SQLite 执行。"""

from __future__ import annotations

import sqlite3

import pytest

from datapilot.domain.query.query_plan import (
    ExecutionCatalog,
    ExecutionField,
    OutputColumn,
)
from datapilot.domain.schemas.analysis_intent import AnalysisIntent
from datapilot.services.query_builder import build_query
from datapilot.services.query_policy import validate_plan

TABLE = "ds_0123456789abcdef0123456789abcdef"


def _catalog() -> ExecutionCatalog:
    return ExecutionCatalog(
        dataset_id="ds_test",
        internal_table_name=TABLE,
        fields=(
            ExecutionField("order_id", "c_0", "text", 0),
            ExecutionField("order_date", "c_1", "date", 1),
            ExecutionField("channel", "c_2", "text", 2),
            ExecutionField("amount", "c_4", "real", 4),
        ),
    )


def _intent(grain: str, **overrides) -> AnalysisIntent:
    payload = {
        "schema_version": "1.0",
        "dataset_id": "ds_test",
        "measure": {"kind": "field", "field_id": "amount", "aggregation": "sum"},
        "dimensions": [{"field_id": "order_date", "grain": grain}],
        "filters": [],
        "order_by": [],
        "comparison": None,
        "limit": None,
    }
    payload.update(overrides)
    return AnalysisIntent.model_validate(payload)


@pytest.mark.parametrize("grain", ["week", "month", "quarter"])
def test_plan_has_period_projection_group_and_time_order(grain):
    catalog = _catalog()
    plan = build_query(_intent(grain), catalog)
    validate_plan(plan, catalog)

    assert plan.output_columns[0] == OutputColumn(
        name="order_date",
        source_field_id="order_date",
        aggregation=None,
        data_type="date" if grain == "week" else "text",
        semantic="time_period",
        time_grain=grain,
    )
    assert plan.output_columns[1].name == "sum_amount"
    assert plan.output_columns[1].data_type == "real"
    assert "GROUP BY" in plan.data_sql
    assert 'ORDER BY "order_date" ASC' in plan.data_sql
    assert "IS NOT NULL" in plan.data_sql
    assert "count(*)" in plan.count_sql.lower()


def test_legacy_output_metadata_defaults_to_none():
    plan = build_query(
        _intent("month", dimensions=[{"field_id": "channel"}]), _catalog()
    )
    assert plan.output_columns[0].semantic is None
    assert plan.output_columns[0].time_grain is None


@pytest.mark.parametrize(
    ("grain", "expected"),
    [
        (
            "week",
            [
                ("2025-12-29", 3.0),
                ("2026-03-30", 12.0),
                ("2026-11-30", 16.0),
            ],
        ),
        (
            "month",
            [
                ("2025-12", 1.0),
                ("2026-01", 2.0),
                ("2026-03", 4.0),
                ("2026-04", 8.0),
                ("2026-12", 16.0),
            ],
        ),
        (
            "quarter",
            [
                ("2025-Q4", 1.0),
                ("2026-Q1", 6.0),
                ("2026-Q2", 8.0),
                ("2026-Q4", 16.0),
            ],
        ),
    ],
)
def test_sqlite_natural_period_boundaries_and_null_dates(grain, expected):
    catalog = _catalog()
    plan = build_query(_intent(grain), catalog)
    validate_plan(plan, catalog)

    connection = sqlite3.connect(":memory:")
    connection.execute(f'CREATE TABLE "{TABLE}" (c_1 TEXT, c_4 TEXT)')
    connection.executemany(
        f'INSERT INTO "{TABLE}" (c_1, c_4) VALUES (?, ?)',
        [
            ("2025-12-29", "1"),
            ("2026-01-01", "2"),
            ("2026-03-31", "4"),
            ("2026-04-01", "8"),
            ("2026-12-06", "16"),
            ("2026-02-30", "32"),
            (None, "64"),
            ("not-a-date", "128"),
        ],
    )

    rows = connection.execute(plan.data_sql, plan.data_params).fetchall()
    assert rows == expected
    matched = connection.execute(plan.count_sql, plan.count_params).fetchone()[0]
    assert matched == 5
    connection.close()


def test_strict_calendar_guard_keeps_month_end_leap_day_and_datetime():
    catalog = _catalog()
    plan = build_query(_intent("month"), catalog)
    validate_plan(plan, catalog)
    connection = sqlite3.connect(":memory:")
    connection.execute(f'CREATE TABLE "{TABLE}" (c_1 TEXT, c_4 TEXT)')
    connection.executemany(
        f'INSERT INTO "{TABLE}" (c_1, c_4) VALUES (?, ?)',
        [
            ("2024-02-29", "1"),
            ("2026-02-28", "2"),
            ("2026-01-01 10:20:30", "4"),
            ("2026-02-30", "8"),
            ("2026-13-01", "16"),
        ],
    )
    rows = connection.execute(plan.data_sql, plan.data_params).fetchall()
    assert rows == [("2024-02", 1.0), ("2026-01", 4.0), ("2026-02", 2.0)]
    assert connection.execute(plan.count_sql, plan.count_params).fetchone()[0] == 3
    connection.close()


def test_time_range_still_filters_without_changing_month_grain():
    intent = _intent(
        "month",
        time_range={
            "kind": "absolute",
            "field_id": "order_date",
            "start": "2026-01-01",
            "end": "2026-03-31",
        },
    )
    catalog = _catalog()
    plan = build_query(intent, catalog)
    validate_plan(plan, catalog)
    assert plan.data_params == ("2026-01-01", "2026-03-31")
    assert "substr(date(" in plan.data_sql
    assert ", 1, 7)" in plan.data_sql
    assert "2026-01" not in plan.data_sql
