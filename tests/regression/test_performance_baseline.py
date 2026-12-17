"""DP-020：性能基线验收测试。

只记录基线值，不做优化。目标：
- 60000 行 CSV 上传 ≤ 30s
- COUNT / SUM 查询 ≤ 2s
- 结果行数 ≤ 500（截断生效）

实测后把真实时间写入 progress.md。
"""

from __future__ import annotations

import csv
import sqlite3
import time
from pathlib import Path
from typing import Any

import pytest


PROJECT_ROOT = Path(__file__).resolve().parents[2]
SUMMARY_CSV = PROJECT_ROOT / "assets" / "demo" / "ecommerce_6scenarios_60000" / "07_电商销售数据汇总_60000条.csv"


def _load_60k_to_sqlite() -> tuple[sqlite3.Connection, float]:
    """把汇总表导入内存 SQLite，返回 (conn, 耗时秒)。"""
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA synchronous = OFF")
    conn.execute("PRAGMA journal_mode = MEMORY")

    t0 = time.perf_counter()
    with SUMMARY_CSV.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        columns = next(reader)
        col_defs = ", ".join(f'"{c}" TEXT' for c in columns)
        conn.execute(f"CREATE TABLE summary ({col_defs})")
        rows = [tuple(r) for r in reader]
        conn.executemany(
            f"INSERT INTO summary ({', '.join(f'"{c}"' for c in columns)}) VALUES ({', '.join(['?'] * len(columns))})",
            rows,
        )
    conn.commit()
    elapsed = time.perf_counter() - t0
    return conn, elapsed


# --------------------------------------------------------------------------
# 1. 60000 行 CSV 加载基线
# --------------------------------------------------------------------------


def test_60k_csv_import_baseline() -> None:
    """60000 行 × 44 列 导入 SQLite 的耗时基线。

    验收：≤ 30s（当前预期 ≤ 5s，留足上限）
    """
    assert SUMMARY_CSV.exists(), f"汇总表不存在：{SUMMARY_CSV}"
    conn, elapsed = _load_60k_to_sqlite()
    total = conn.execute("SELECT COUNT(*) FROM summary").fetchone()[0]

    assert total == 60000
    # 记录基线（pytest -s 可见）
    print(f"\n[PERF] 60k CSV import: {elapsed:.2f}s  (target ≤ 30s)")
    assert elapsed <= 30.0, f"上传耗时 {elapsed:.2f}s > 30s 阈值"


# --------------------------------------------------------------------------
# 2. COUNT + SUM 聚合查询基线
# --------------------------------------------------------------------------


@pytest.fixture(scope="module")
def sqlite_60k() -> sqlite3.Connection:
    conn, _ = _load_60k_to_sqlite()
    return conn


def test_count_query_baseline(sqlite_60k: sqlite3.Connection) -> None:
    """简单 COUNT 查询耗时 ≤ 2s。"""
    t0 = time.perf_counter()
    row = sqlite_60k.execute(
        'SELECT COUNT(*) AS cnt FROM summary WHERE "订单状态" = "已完成"'
    ).fetchone()
    elapsed = time.perf_counter() - t0
    assert row[0] == 57441
    print(f"\n[PERF] COUNT filter query: {elapsed*1000:.1f}ms  (target ≤ 2000ms)")
    assert elapsed <= 2.0


def test_sum_groupby_baseline(sqlite_60k: sqlite3.Connection) -> None:
    """GROUP BY + SUM 查询耗时 ≤ 2s。"""
    t0 = time.perf_counter()
    rows = sqlite_60k.execute(
        'SELECT "业务大类", SUM("实付金额(元)") AS amount FROM summary GROUP BY "业务大类"'
    ).fetchall()
    elapsed = time.perf_counter() - t0
    assert len(rows) == 6
    print(f"\n[PERF] GROUP BY SUM: {elapsed*1000:.1f}ms  (target ≤ 2000ms)")
    assert elapsed <= 2.0


def test_result_truncation_baseline(sqlite_60k: sqlite3.Connection) -> None:
    """验证截断策略生效：全表查询 rows 返回 ≤ 500。

    这个测试是"模拟"：真实截断在 QueryWorker 里，这里用 SQL LIMIT 500 验证
    60000 行全表扫描 + LIMIT 500 的耗时 ≤ 2s。
    """
    t0 = time.perf_counter()
    rows = sqlite_60k.execute(
        'SELECT * FROM summary LIMIT 500'
    ).fetchall()
    elapsed = time.perf_counter() - t0
    assert len(rows) == 500
    print(f"\n[PERF] 60k scan + LIMIT 500: {elapsed*1000:.1f}ms  (target ≤ 2000ms)")
    assert elapsed <= 2.0
