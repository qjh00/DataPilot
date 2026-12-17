"""DP-022b 意图字段透传契约测试（E2E：真实 QueryWorker 子进程 + oracle 对照）。

SpecDD 依据：specs/11-increment-prd-v0.2.md DP-022。
范围：组合字段（filters / dimensions / time_range / order_by / limit）经
QueryBuilder → 只读子进程执行 → ResultView 的答案正确性与截断语义。
标准答案来自 tests/oracle/independent_calculator.py（独立计算器）；
日期范围类 oracle 不支持的场景使用固定夹具手算常量（夹具内容固定、无随机）。
"""
from __future__ import annotations

import csv
from pathlib import Path

import pytest

from datapilot.domain.query.query_plan import ExecutionCatalog, ExecutionField
from datapilot.domain.schemas.analysis_intent import AnalysisIntent
from datapilot.infrastructure.analytics.sqlite_catalog import AnalyticsCatalog
from datapilot.services.query_builder import build_query
from datapilot.worker.worker_client import run_query
from tests.oracle.independent_calculator import calculate

SCHEMA = "1.0"
DATASET_ID = "ds_test"
TABLE = "ds_0123456789abcdef0123456789abcdef"

CLEAN_FIELDS = [
    ExecutionField("order_id", "c_0", "text", 0),
    ExecutionField("order_date", "c_1", "date", 1),
    ExecutionField("category_code", "c_2", "text", 2),
    ExecutionField("quantity", "c_3", "integer", 3),
    ExecutionField("amount", "c_4", "real", 4),
    ExecutionField("status", "c_5", "text", 5),
]


def _catalog() -> ExecutionCatalog:
    return ExecutionCatalog(
        dataset_id=DATASET_ID,
        internal_table_name=TABLE,
        fields=tuple(CLEAN_FIELDS),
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


def _load_fixture_db(tmp_path: Path, fixture_path: Path):
    """把夹具 CSV 写入临时文件分析库（供子进程以 mode=ro 打开），空字符串→None。"""
    db_path = tmp_path / "analytics.db"
    cat = AnalyticsCatalog(db_path)
    conn = cat.connect()
    try:
        cat.create_table(conn, TABLE, len(CLEAN_FIELDS))
        field_ids = [f.field_id for f in CLEAN_FIELDS]
        rows: list[tuple] = []
        with fixture_path.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                vals = []
                for fid in field_ids:
                    raw = row.get(fid, "")
                    vals.append(None if raw == "" else raw)
                rows.append(tuple(vals))
        cat.insert_rows(conn, TABLE, rows, len(CLEAN_FIELDS))
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        conn.close()
    return db_path


def _oracle(query: dict, fixture_dir: Path):
    return calculate({"fixture": "clean_small.csv", "query": query}, fixture_dir)


# ---------- 正常：组合字段答案正确性 ----------


def test_e2e_filters_combo_sum_matches_oracle(tmp_path, built_fixtures):
    """filters(eq+gte) 组合：结果值与独立计算器一致。"""
    fixture_dir, _ = built_fixtures
    db_path = _load_fixture_db(tmp_path, fixture_dir / "clean_small.csv")
    intent = _intent(
        filters=[
            {"field_id": "status", "op": "eq", "value": "paid"},
            {"field_id": "quantity", "op": "gte", "value": "2"},
        ]
    )
    plan = build_query(intent, _catalog())

    result = run_query(db_path, plan, timeout_seconds=15, max_result_rows=500)

    expected = _oracle(
        {
            "filters": [
                {"field": "status", "op": "eq", "value": "paid"},
                {"field": "quantity", "op": "gte", "value": "2"},
            ],
            "aggregation": "sum",
            "field": "amount",
        },
        fixture_dir,
    )
    assert result.row_count == 1
    assert float(result.rows[0][0]) == pytest.approx(float(expected.rows[0]["sum_amount"]))
    # total_row_count 语义 = 命中过滤条件的数据行数（3 行：A001/A003/A006），与既有基线一致
    assert result.total_row_count == 3


def test_e2e_group_by_dimension_order_matches_oracle(tmp_path, built_fixtures):
    """dimensions + order_by(dimension asc)：分组答案与排序与 oracle 一致。"""
    fixture_dir, _ = built_fixtures
    db_path = _load_fixture_db(tmp_path, fixture_dir / "clean_small.csv")
    intent = _intent(
        dimensions=[{"field_id": "category_code"}],
        order_by=[{"target": "dimension", "field_id": "category_code", "direction": "asc"}],
    )
    plan = build_query(intent, _catalog())

    result = run_query(db_path, plan, timeout_seconds=15, max_result_rows=500)

    expected = _oracle(
        {"aggregation": "sum", "field": "amount", "group_by": "category_code"},
        fixture_dir,
    )
    got_names = [row[0] for row in result.rows]
    want_names = [r["category_code"] for r in expected.rows]
    assert got_names == want_names
    assert [float(row[1]) for row in result.rows] == pytest.approx(
        [float(r["sum_amount"]) for r in expected.rows]
    )


def test_e2e_time_range_combo_sum_matches_fixed_expectation(tmp_path, built_fixtures):
    """absolute time_range 组合：oracle 不支持日期比较，用固定夹具手算常量对照。

    clean_small 2026-01-02..2026-01-04 的 amount：
    A003=100 + A004=90 + A005=500 + A006=240 + A007=450 + A008=0 = 1380
    """
    fixture_dir, _ = built_fixtures
    db_path = _load_fixture_db(tmp_path, fixture_dir / "clean_small.csv")
    intent = _intent(
        time_range={
            "kind": "absolute",
            "field_id": "order_date",
            "start": "2026-01-02",
            "end": "2026-01-04",
        }
    )
    plan = build_query(intent, _catalog())

    result = run_query(db_path, plan, timeout_seconds=15, max_result_rows=500)

    assert float(result.rows[0][0]) == pytest.approx(1380.0)


# ---------- 边界：limit 裁剪与截断语义 ----------


def test_e2e_user_limit_trims_and_marks_truncated(tmp_path, built_fixtures):
    """filters + limit=3：保留 3 行、截断标记、总行数 = 过滤后总数（oracle 对照）。"""
    fixture_dir, _ = built_fixtures
    db_path = _load_fixture_db(tmp_path, fixture_dir / "clean_small.csv")
    intent = _intent(
        measure={"kind": "rows"},
        filters=[{"field_id": "status", "op": "eq", "value": "paid"}],
        limit=3,
    )
    plan = build_query(intent, _catalog())

    result = run_query(
        db_path, plan, timeout_seconds=15, max_result_rows=500, user_limit=3
    )

    expected = _oracle(
        {
            "filters": [{"field": "status", "op": "eq", "value": "paid"}],
            "select": [f.field_id for f in CLEAN_FIELDS],
            "limit": 3,
        },
        fixture_dir,
    )
    assert result.row_count == 3
    assert result.truncated is True
    assert result.total_row_count == 7
    assert [row[0] for row in result.rows] == [r["order_id"] for r in expected.rows]


def test_e2e_count_distinct_combo_matches_oracle(tmp_path, built_fixtures):
    """count_distinct 聚合经真实链路返回正确去重数（oracle 对照）。"""
    fixture_dir, _ = built_fixtures
    db_path = _load_fixture_db(tmp_path, fixture_dir / "clean_small.csv")
    intent = _intent(
        measure={"kind": "field", "field_id": "category_code", "aggregation": "count_distinct"}
    )
    plan = build_query(intent, _catalog())

    result = run_query(db_path, plan, timeout_seconds=15, max_result_rows=500)

    expected = _oracle(
        {"aggregation": "count_distinct", "field": "category_code"},
        fixture_dir,
    )
    assert int(result.rows[0][0]) == int(expected.rows[0]["count_distinct_category_code"])


def test_e2e_combo_result_hash_stable_across_runs(tmp_path, built_fixtures):
    """同一组合意图重复执行：result_hash 一致（同源可核验）。"""
    fixture_dir, _ = built_fixtures
    db_path = _load_fixture_db(tmp_path, fixture_dir / "clean_small.csv")
    intent = _intent(
        dimensions=[{"field_id": "category_code"}],
        filters=[{"field_id": "quantity", "op": "gte", "value": "1"}],
        order_by=[{"target": "dimension", "field_id": "category_code", "direction": "desc"}],
    )
    plan = build_query(intent, _catalog())

    r1 = run_query(db_path, plan, timeout_seconds=15, max_result_rows=500)
    r2 = run_query(db_path, plan, timeout_seconds=15, max_result_rows=500)

    assert r1.result_hash == r2.result_hash
    assert r1.rows == r2.rows
