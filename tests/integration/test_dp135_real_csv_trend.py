"""DP-135：固定真实 CSV 的 12 个趋势场景，独立 Decimal 行级 oracle。

仅当 DP135_REAL_CSV_PATH 指向 SHA-256 固定的 source.csv 时运行；
零模型、零网络。不修改 DP-133 原始证据。
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import sqlite3
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from datapilot.domain.query.query_plan import ExecutionCatalog, ExecutionField
from datapilot.domain.schemas.analysis_intent import AnalysisIntent
from datapilot.services.query_builder import build_query
from datapilot.services.query_policy import validate_plan
from datapilot.worker.worker_client import run_query

pytestmark = pytest.mark.skipif(
    not os.environ.get("DP135_REAL_CSV_PATH"),
    reason="设置 DP135_REAL_CSV_PATH 后运行 DP-135 固定 CSV 验收",
)

ROOT = Path(__file__).resolve().parents[2]
CSV_SHA = "cef8ab9caf99bd9bf5ec159ad8bfee337c50bafc380d457c3d2d17701d3d6353"
TABLE = "ds_" + "35" * 16
DATE_ID = "trade_date"
AMOUNT_ID = "net_sales"
QUANTITY_ID = "quantity"
CHANNEL_ID = "channel"


def _source_rows() -> list[dict[str, str]]:
    path = Path(os.environ["DP135_REAL_CSV_PATH"])
    if hashlib.sha256(path.read_bytes()).hexdigest() != CSV_SHA:
        raise AssertionError("DP135 CSV SHA-256 不匹配")
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def _catalog() -> ExecutionCatalog:
    return ExecutionCatalog(
        "dp135",
        TABLE,
        (
            ExecutionField(DATE_ID, "c_0", "date", 0),
            ExecutionField(AMOUNT_ID, "c_1", "real", 1),
            ExecutionField(QUANTITY_ID, "c_2", "real", 2),
            ExecutionField(CHANNEL_ID, "c_3", "text", 3),
        ),
    )


def _shift_months(value: date, months: int) -> date:
    month_index = value.year * 12 + value.month - 1 - months
    year, month0 = divmod(month_index, 12)
    month = month0 + 1
    import calendar

    return date(year, month, min(value.day, calendar.monthrange(year, month)[1]))


def _oracle(rows, case) -> list[tuple[str, Decimal]]:
    grain = case["grain"]
    maximum = max(date.fromisoformat(r["交易日期"][:10]) for r in rows if r["交易日期"])
    lower = None
    if relative := case.get("relative_range"):
        value, unit = relative["value"], relative["unit"]
        if unit == "day":
            lower = maximum - timedelta(days=value)
        elif unit == "month":
            lower = _shift_months(maximum, value)
        else:
            raise AssertionError(unit)
    absolute = case.get("absolute_range")
    expected: dict[str, Decimal] = defaultdict(Decimal)
    measure_source = case["measure_source"]
    for row in rows:
        if not row["交易日期"]:
            continue
        day = date.fromisoformat(row["交易日期"][:10])
        if lower is not None and not (lower <= day <= maximum):
            continue
        if absolute and not (absolute["start"] <= day.isoformat() <= absolute["end"]):
            continue
        if filter_spec := case.get("filter"):
            if row[filter_spec["source"]] != filter_spec["value"]:
                continue
        raw = row[measure_source]
        if not raw:
            continue
        try:
            value = Decimal(raw)
        except Exception:
            continue
        if grain == "month":
            key = day.strftime("%Y-%m")
        elif grain == "quarter":
            key = f"{day.year}-Q{(day.month - 1) // 3 + 1}"
        else:
            key = (day - timedelta(days=day.weekday())).isoformat()
        expected[key] += value
    return sorted(expected.items())


def _intent(case) -> AnalysisIntent:
    measure_id = QUANTITY_ID if case["measure_source"] == "数量" else AMOUNT_ID
    payload = {
        "schema_version": "1.0",
        "dataset_id": "dp135",
        "measure": {"kind": "field", "field_id": measure_id, "aggregation": "sum"},
        "dimensions": [{"field_id": DATE_ID, "grain": case["grain"]}],
        "filters": [],
        "order_by": [],
        "limit": None,
        "comparison": None,
    }
    if filter_spec := case.get("filter"):
        payload["filters"].append(
            {"field_id": CHANNEL_ID, "op": "eq", "value": filter_spec["value"]}
        )
    if relative := case.get("relative_range"):
        payload["time_range"] = {
            "kind": "relative", "field_id": DATE_ID, **relative,
            "anchor": "dataset_max_date",
        }
    if absolute := case.get("absolute_range"):
        payload["time_range"] = {"kind": "absolute", "field_id": DATE_ID, **absolute}
    return AnalysisIntent.model_validate(payload)


@pytest.fixture(scope="module")
def real_db(tmp_path_factory):
    rows = _source_rows()
    path = tmp_path_factory.mktemp("dp135-real-csv") / "analytics.db"
    connection = sqlite3.connect(path)
    connection.execute(f'CREATE TABLE "{TABLE}" (c_0 TEXT, c_1 TEXT, c_2 TEXT, c_3 TEXT)')
    connection.executemany(
        f'INSERT INTO "{TABLE}" VALUES (?, ?, ?, ?)',
        [
            (r["交易日期"], r["商品净销售额(元)"], r["数量"], r["渠道"])
            for r in rows
        ],
    )
    connection.commit()
    connection.close()
    return path, rows


def test_all_12_dp133_trend_cases_match_independent_decimal_oracle(real_db):
    db_path, source_rows = real_db
    cases = json.loads((ROOT / "evals/cases/dp133_trend_cases.json").read_text(encoding="utf-8"))["cases"]
    assert len(cases) == 12
    catalog = _catalog()
    failures = []
    summary = []
    for case in cases:
        expected = _oracle(source_rows, case)
        plan = build_query(_intent(case), catalog)
        validate_plan(plan, catalog)
        result = run_query(
            db_path, plan, timeout_seconds=30, max_result_rows=500
        )
        assert result.columns[0].semantic == "time_period", case["id"]
        assert result.columns[0].time_grain == case["grain"], case["id"]
        actual_pairs = [(str(key), Decimal(str(value))) for key, value in result.rows]
        ok = len(actual_pairs) == len(expected) and all(
            actual_key == expected_key and abs(actual_value - expected_value) <= Decimal("0.01")
            for (actual_key, actual_value), (expected_key, expected_value) in zip(actual_pairs, expected)
        )
        summary.append({"id": case["id"], "groups": len(actual_pairs), "pass": ok})
        if not ok:
            failures.append({"id": case["id"], "actual": actual_pairs[:5], "expected": expected[:5]})
        if count := case["expected_probe"].get("unfiltered_group_count"):
            assert len(actual_pairs) == count, case["id"]
        if keys := case["expected_probe"].get("expected_keys"):
            assert [row[0] for row in actual_pairs] == keys, case["id"]
    assert not failures, json.dumps(failures, ensure_ascii=False, default=str)[:8000]
    print("DP135_REAL_CSV_SUMMARY " + json.dumps(summary, ensure_ascii=False))
