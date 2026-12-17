"""DP-134：相对时间计划经 QueryPolicy 后由真实只读 worker 执行。

零模型、零网络。小数据集用手工边界；真实 CSV 仅在显式设置
DP134_REAL_CSV_PATH 时运行，并以固定 SHA-256 和独立 Python 日期/Decimal 计算核对。
"""
from __future__ import annotations

import csv
import dataclasses
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from datapilot.domain.query.query_plan import ExecutionCatalog, ExecutionField
from datapilot.domain.schemas.analysis_intent import AnalysisIntent
from datapilot.services.query_builder import build_query
from datapilot.services.query_policy import validate_plan

DATASET_ID = "ds_dp134_exec"
TABLE = "ds_" + "d4" * 16
CSV_SHA256 = "cef8ab9caf99bd9bf5ec159ad8bfee337c50bafc380d457c3d2d17701d3d6353"
PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _catalog() -> ExecutionCatalog:
    return ExecutionCatalog(
        dataset_id=DATASET_ID,
        internal_table_name=TABLE,
        fields=(
            ExecutionField("order_id", "c_0", "text", 0),
            ExecutionField("amount", "c_1", "real", 1),
            ExecutionField("channel", "c_2", "text", 2),
            ExecutionField("trade_date", "c_3", "date", 3),
        ),
    )


def _intent(value: int = 7, unit: str = "day", *, dimensions: bool = True):
    return AnalysisIntent.model_validate(
        {
            "schema_version": "1.0",
            "dataset_id": DATASET_ID,
            "measure": {"kind": "field", "field_id": "amount", "aggregation": "sum"},
            "dimensions": [{"field_id": "channel"}] if dimensions else [],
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


def _create_db(path: Path, rows: list[tuple]) -> None:
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            f'CREATE TABLE "{TABLE}" '
            "(c_0 TEXT, c_1 TEXT, c_2 TEXT, c_3 TEXT)"
        )
        conn.executemany(
            f'INSERT INTO "{TABLE}" (c_0,c_1,c_2,c_3) VALUES (?,?,?,?)', rows
        )
        conn.commit()
    finally:
        conn.close()


def _run_worker(db_path: Path, plan) -> dict:
    request = {
        "db_path": str(db_path),
        "plan": dataclasses.asdict(plan),
        "timeout_seconds": 15,
        "max_result_rows": 500,
        "user_limit": None,
    }
    env = {**os.environ, "PYTHONPATH": str(PROJECT_ROOT), "PYTHONIOENCODING": "utf-8"}
    completed = subprocess.run(
        [sys.executable, "-B", "-m", "datapilot.worker.query_worker"],
        input=json.dumps(request, ensure_ascii=False),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=PROJECT_ROOT,
        env=env,
        timeout=60,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr[-4000:]
    return json.loads(completed.stdout)


def _execute(db_path: Path, intent) -> tuple[dict, object]:
    catalog = _catalog()
    plan = build_query(intent, catalog)
    validate_plan(plan, catalog)
    result = _run_worker(db_path, plan)
    return result, plan


@pytest.fixture
def boundary_db(tmp_path: Path) -> Path:
    db = tmp_path / "boundary_analytics.db"
    _create_db(
        db,
        [
            ("before", "10", "排除", "2026-01-02"),
            ("on-start", "20", "甲组", "2026-01-03"),
            ("inside", "40", "甲组", "2026-01-04"),
            ("on-max", "30", "乙组", "2026-01-10"),
        ],
    )
    return db


def test_worker_executes_relative_query_with_inclusive_boundary(boundary_db):
    result, plan = _execute(boundary_db, _intent(7, "day"))

    assert plan.data_params == ("-7 day",)
    assert plan.count_params == ("-7 day",)
    assert result["total_row_count"] == 3  # 2026-01-03、01-04、01-10
    assert result["row_count"] == 2  # 两个渠道答案行
    values = {row[0]: float(row[1]) for row in result["rows"]}
    assert values == {"甲组": pytest.approx(60.0), "乙组": pytest.approx(30.0)}
    assert result["truncated"] is False


@pytest.mark.parametrize(
    ("value", "unit"),
    [(7, "day"), (30, "day"), (2, "week"), (1, "month"), (1, "quarter"), (1, "year")],
)
def test_worker_relative_units_smoke(boundary_db, value, unit):
    result, _ = _execute(boundary_db, _intent(value, unit, dimensions=False))
    assert result["total_row_count"] >= 1
    assert result["rows"]


def test_worker_empty_when_anchor_is_null(tmp_path):
    db = tmp_path / "empty_anchor.db"
    _create_db(db, [("null-date", "10", "甲组", None)])
    result, _ = _execute(db, _intent(7, "day"))
    assert result["total_row_count"] == 0
    assert result["rows"] == []
    assert result["empty"] is True


def _load_real_csv() -> tuple[list[dict], str]:
    raw = Path(os.environ["DP134_REAL_CSV_PATH"])
    digest = hashlib.sha256(raw.read_bytes()).hexdigest()
    if digest != CSV_SHA256:
        raise AssertionError(f"DP134 CSV SHA-256 不匹配: {digest}")
    with raw.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle)), digest


def _python_expected(rows: list[dict], days: int):
    dates = [date.fromisoformat(r["交易日期"][:10]) for r in rows if r["交易日期"]]
    maximum = max(dates)
    start = maximum - timedelta(days=days)
    selected = [r for r, d in zip(rows, dates) if d >= start]
    total = sum(Decimal(r["商品净销售额(元)"] or "0") for r in selected)
    by_channel = defaultdict(Decimal)
    for row in selected:
        by_channel[row["渠道"]] += Decimal(row["商品净销售额(元)"] or "0")
    return maximum, start, len(selected), total, by_channel


def test_real_csv_7_and_30_day_independent_amounts(tmp_path):
    if not os.environ.get("DP134_REAL_CSV_PATH"):
        pytest.skip("设置 DP134_REAL_CSV_PATH 后执行固定真实 CSV 核对")
    rows, digest = _load_real_csv()
    assert len(rows) == 10000

    db = tmp_path / "real_csv_analytics.db"
    conn = sqlite3.connect(db)
    try:
        conn.execute(f'CREATE TABLE "{TABLE}" (c_0 TEXT,c_1 TEXT,c_2 TEXT,c_3 TEXT)')
        conn.executemany(
            f'INSERT INTO "{TABLE}" (c_1,c_2,c_3) VALUES (?,?,?)',
            [
                (r["商品净销售额(元)"], r["渠道"], r["交易日期"][:10])
                for r in rows
            ],
        )
        conn.commit()
    finally:
        conn.close()

    max_date, start7, count7, total7, channels7 = _python_expected(rows, 7)
    max30, start30, count30, total30, _ = _python_expected(rows, 30)
    assert max_date == max30 == date(2026, 11, 30)
    assert start7 == date(2026, 11, 23)
    assert start30 == date(2026, 10, 31)
    assert (count7, total7) == (288, Decimal("58078.77"))
    assert (count30, total30) == (1147, Decimal("219803.13"))

    result7, _ = _execute(db, _intent(7, "day"))
    assert result7["total_row_count"] == count7
    assert result7["row_count"] == 6
    actual_channels = {row[0]: float(row[1]) for row in result7["rows"]}
    assert set(actual_channels) == set(channels7)
    for name, expected in channels7.items():
        assert actual_channels[name] == pytest.approx(float(expected), abs=0.02)

    result30, _ = _execute(db, _intent(30, "day", dimensions=False))
    assert result30["total_row_count"] == count30
    assert result30["row_count"] == 1
    assert float(result30["rows"][0][0]) == pytest.approx(float(total30), abs=0.02)
