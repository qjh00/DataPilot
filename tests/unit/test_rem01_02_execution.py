"""REM-01/02：固定意图的确定性查询回归，不调用模型。"""

from __future__ import annotations

import sqlite3

import pytest

from datapilot.domain.query.query_plan import ExecutionCatalog, ExecutionField
from datapilot.domain.schemas.analysis_intent import AnalysisIntent
from datapilot.services.query_builder import build_query
from datapilot.services.query_policy import validate_plan

TABLE = "ds_0123456789abcdef0123456789abcdef"
CATALOG = ExecutionCatalog(
    dataset_id="ds_rem",
    internal_table_name=TABLE,
    fields=(
        ExecutionField("order_date", "c_0", "date", 0),
        ExecutionField("amount", "c_1", "real", 1),
        ExecutionField("channel", "c_2", "text", 2),
    ),
)


def _intent(*, grain: str | None = None, start: str | None = None, end: str | None = None,
            channel: str | None = None) -> AnalysisIntent:
    payload = {
        "schema_version": "1.0",
        "dataset_id": "ds_rem",
        "measure": {"kind": "field", "field_id": "amount", "aggregation": "sum"},
        "dimensions": [{"field_id": "order_date", "grain": grain}] if grain else [],
        "filters": [],
        "order_by": [],
        "comparison": None,
        "limit": None,
    }
    if start and end:
        payload["time_range"] = {
            "kind": "absolute", "field_id": "order_date", "start": start, "end": end,
        }
    if channel:
        payload["filters"].append({"field_id": "channel", "op": "eq", "value": channel})
    return AnalysisIntent.model_validate(payload)


@pytest.fixture()
def connection():
    conn = sqlite3.connect(":memory:")
    conn.execute(f'CREATE TABLE "{TABLE}" (c_0 TEXT, c_1 TEXT, c_2 TEXT)')
    conn.executemany(
        f'INSERT INTO "{TABLE}" VALUES (?, ?, ?)',
        [
            ("2026-05-15", "25", "天猫"),
            ("2026-07-15", "10", "京东"),
            ("2026-08-03", "20", "天猫"),
            ("2026-08-09", "30", "京东"),
            ("2026-08-31", "40", "天猫"),
            ("2026-09-01", "50", "京东"),
        ],
    )
    yield conn
    conn.close()


def test_before_date_min_absolute_query_has_zero_rows_not_refusal(connection):
    plan = build_query(_intent(start="2020-01-01", end="2020-01-31"), CATALOG)
    validate_plan(plan, CATALOG)
    rows = connection.execute(plan.data_sql, plan.data_params).fetchall()
    matched = connection.execute(plan.count_sql, plan.count_params).fetchone()[0]
    # 无维度的 SUM 聚合保留一行 NULL；是否 EMPTY 由结果层结合 matched=0 判定。
    assert rows == [(None,)]
    assert matched == 0


@pytest.mark.parametrize(
    ("grain", "expected"),
    [
        ("month", [("2026-08", 90.0)]),
        ("quarter", [("2026-Q3", 90.0)]),
        ("week", [("2026-08-03", 50.0), ("2026-08-31", 40.0)]),
    ],
)
def test_august_grain_filters_before_grouping(connection, grain, expected):
    plan = build_query(
        _intent(grain=grain, start="2026-08-01", end="2026-08-31"), CATALOG
    )
    validate_plan(plan, CATALOG)
    rows = connection.execute(plan.data_sql, plan.data_params).fetchall()
    assert rows == expected


def test_m022_approved_historical_intent_is_analysis_with_may_absolute_range():
    """M-022 新口径：可以查询，但不得改写成其他月份或未来预测。"""
    import json
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "evals" / "runners"))
    import evaluate_model

    cases = json.loads(
        (root / "tests" / "golden" / "model_cases.json").read_text(encoding="utf-8")
    )["cases"]
    case = next(c for c in cases if c["case_id"] == "M-022")
    expected = evaluate_model._expected_from_case(case)
    assert expected["outcome"] == "analysis"
    assert expected["measure_kind"] == "field"
    assert expected["field_id"] == "amount"
    assert expected["aggregation"] == "sum"
    assert expected["dimensions"] == []
    assert expected["has_filters"] is False
    assert expected["time_range"] == {
        "kind": "absolute",
        "field_id": "order_date",
        "start": "2025-05-01",
        "end": "2025-05-31",
    }

    intent = _intent(start="2025-05-01", end="2025-05-31")
    actual = intent.model_dump()
    assert evaluate_model._eval(
        _model_output(intent), expected
    )["overall_match"] is True


def test_m022_may_query_has_zero_matches_and_normalizes_to_empty(connection):
    """SQL 的 SUM(NULL) 行不能作为金额展示，终态必须是 EMPTY、0 个答案。"""
    from datapilot.domain.results.result_view import ColumnMeta, ResultView
    from datapilot.services.analysis_orchestrator import AnalysisOrchestrator

    intent = _intent(start="2025-05-01", end="2025-05-31")
    plan = build_query(intent, CATALOG)
    validate_plan(plan, CATALOG)
    rows = connection.execute(plan.data_sql, plan.data_params).fetchall()
    matched = connection.execute(plan.count_sql, plan.count_params).fetchone()[0]
    assert rows == [(None,)]
    assert matched == 0

    result = ResultView(
        columns=(ColumnMeta(name="sum_amount", data_type="real"),),
        rows=tuple(rows),
        row_count=len(rows),
        total_row_count=matched,
        truncated=False,
        empty=False,
        result_hash="1" * 64,
        elapsed_ms=1,
    )
    orchestrator = object.__new__(AnalysisOrchestrator)
    state, row_count, total, truncated, data = orchestrator._normalize_result(
        intent, result, plan=plan
    )
    assert state.value == "EMPTY"
    assert (row_count, total, truncated) == (0, 0, False)
    assert data["rows"] == []
    assert data["matched_row_count"] == 0
    assert data["answer_total_row_count"] == 0
    assert data["answer_total_known"] is True
    assert data["empty"] is True

    # 同年相邻月份有数据，排除日期列失效、过滤条件恒假或整表为空。
    may_2026 = _intent(start="2026-05-01", end="2026-05-31")
    control_plan = build_query(may_2026, CATALOG)
    validate_plan(control_plan, CATALOG)
    control_rows = connection.execute(
        control_plan.data_sql, control_plan.data_params
    ).fetchall()
    control_matched = connection.execute(
        control_plan.count_sql, control_plan.count_params
    ).fetchone()[0]
    assert control_rows == [(25.0,)]
    assert control_matched == 1


def test_m022_fixed_real_csv_query_empty_with_nonempty_control():
    """真实 CSV → SQLite → QueryPolicy/build_query；2025-05 空，2026-05 非空。

    该 CSV 的 date_min=2025-09-20，不是 M-022 合成目录的 2026-01-01；
    这里验证同一“过早历史月份”执行语义，不冒充原合成目录。
    """
    import csv
    import hashlib
    from decimal import Decimal
    from pathlib import Path

    path = (
        Path(__file__).resolve().parents[2]
        / "assets/demo/ecommerce_6scenarios_60000/"
        / "06_电商多渠道综合经营数据_10000条.csv"
    )
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    assert digest == (
        "7a5557dc0d60db8e16fed9d38e663f6a3e17c5b07b7ce669a9a531c8d19e2972"
    )
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 10_000
    assert not any(r["交易日期"].startswith("2025-05") for r in rows)
    assert sum(r["交易日期"].startswith("2026-05") for r in rows) == 678

    conn = sqlite3.connect(":memory:")
    try:
        conn.execute(f'CREATE TABLE "{TABLE}" (c_0 TEXT, c_1 TEXT, c_2 TEXT)')
        conn.executemany(
            f'INSERT INTO "{TABLE}" VALUES (?, ?, ?)',
            [(r["交易日期"][:10], r["实付金额(元)"], r["渠道"]) for r in rows],
        )
        for start, end, expected_matched in (
            ("2025-05-01", "2025-05-31", 0),
            ("2026-05-01", "2026-05-31", 678),
        ):
            intent = _intent(start=start, end=end)
            plan = build_query(intent, CATALOG)
            validate_plan(plan, CATALOG)
            matched = conn.execute(plan.count_sql, plan.count_params).fetchone()[0]
            data = conn.execute(plan.data_sql, plan.data_params).fetchall()
            assert matched == expected_matched
            if expected_matched == 0:
                assert data == [(None,)]
            else:
                expected_sum = sum(
                    Decimal(r["实付金额(元)"])
                    for r in rows
                    if r["交易日期"].startswith("2026-05")
                )
                assert len(data) == 1
                assert abs(Decimal(str(data[0][0])) - expected_sum) <= Decimal("0.01")
    finally:
        conn.close()


def _model_output(intent: AnalysisIntent):
    from datapilot.domain.schemas import ModelOutput
    from datapilot.domain.schemas.common import SCHEMA_VERSION

    return ModelOutput(
        schema_version=SCHEMA_VERSION,
        outcome="analysis",
        analysis=intent,
    )


def test_channel_filter_and_month_grain_coexist(connection):
    plan = build_query(
        _intent(grain="month", start="2026-08-01", end="2026-08-31", channel="天猫"),
        CATALOG,
    )
    validate_plan(plan, CATALOG)
    rows = connection.execute(plan.data_sql, plan.data_params).fetchall()
    assert rows == [("2026-08", 60.0)]
    assert plan.data_params == ("天猫", "2026-08-01", "2026-08-31")
