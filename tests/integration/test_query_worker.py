"""DP-007 集成测试：只读 QueryWorker 执行 + 结果表格产物。

TDD 依据：开发计划 DP-007；先写测试验证未实现时按预期失败（红）。
覆盖：正常聚合、列顺序与类型、500/501 行截断、0 行结果、哈希稳定性/确定性、
哈希排除 501 行之后的数据、超时无部分成功。
"""
from __future__ import annotations

import csv
import time
from pathlib import Path

import pytest

from datapilot.domain.query.query_plan import (
    ExecutionCatalog,
    ExecutionField,
    OutputColumn,
    QueryPlan,
)
from datapilot.domain.schemas.analysis_intent import AnalysisIntent
from datapilot.infrastructure.analytics.sqlite_catalog import AnalyticsCatalog
from datapilot.services.query_builder import build_query
from datapilot.services.result_service import build_result_view
from datapilot.worker.worker_client import WorkerError, run_query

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

BOUNDARY_FIELDS = [
    ExecutionField("row_id", "c_0", "text", 0),
    ExecutionField("amount", "c_1", "real", 1),
]


def _catalog(fields) -> ExecutionCatalog:
    return ExecutionCatalog(
        dataset_id=DATASET_ID,
        internal_table_name=TABLE,
        fields=tuple(fields),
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


def _load_fixture_db(tmp_path: Path, fixture_path: Path, fields):
    """把夹具 CSV 写入临时文件分析库（供子进程以 mode=ro 打开），空字符串→None。"""
    db_path = tmp_path / "analytics.db"
    cat = AnalyticsCatalog(db_path)
    conn = cat.connect()
    try:
        cat.create_table(conn, TABLE, len(fields))
        field_ids = [f.field_id for f in fields]
        rows: list[tuple] = []
        with fixture_path.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                vals = []
                for fid in field_ids:
                    raw = row.get(fid, "")
                    vals.append(None if raw == "" else raw)
                rows.append(tuple(vals))
        cat.insert_rows(conn, TABLE, rows, len(fields))
        # 把 WAL 检查点回主库，确保只读连接看到完整已提交数据
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        conn.close()
    return db_path


# ---------- 正常执行 ----------


def test_sum_query_returns_result_view(tmp_path, built_fixtures):
    fixture_dir, _ = built_fixtures
    db_path = _load_fixture_db(tmp_path, fixture_dir / "clean_small.csv", CLEAN_FIELDS)
    plan = build_query(_intent(), _catalog(CLEAN_FIELDS))

    result = run_query(db_path, plan, timeout_seconds=15, max_result_rows=500)

    assert [c.name for c in result.columns] == ["sum_amount"]
    assert result.columns[0].data_type == "real"
    assert result.row_count == 1
    assert len(result.rows) == 1
    # clean_small 8 行 amount 合计：200+150+100+90+500+240+450+0 = 1730
    assert float(result.rows[0][0]) == pytest.approx(1730.0)
    assert result.total_row_count == 8
    assert result.truncated is False
    assert result.empty is False
    assert len(result.result_hash) == 64
    assert result.elapsed_ms >= 0


def test_rows_measure_preserves_column_order_and_types(tmp_path, built_fixtures):
    fixture_dir, _ = built_fixtures
    db_path = _load_fixture_db(tmp_path, fixture_dir / "clean_small.csv", CLEAN_FIELDS)
    plan = build_query(_intent(measure={"kind": "rows"}), _catalog(CLEAN_FIELDS))

    result = run_query(db_path, plan, timeout_seconds=15, max_result_rows=500)

    assert [c.name for c in result.columns] == [f.field_id for f in CLEAN_FIELDS]
    assert [c.data_type for c in result.columns] == [
        f.effective_type for f in CLEAN_FIELDS
    ]
    assert result.row_count == 8
    assert result.total_row_count == 8
    assert result.truncated is False


def test_count_aggregation_returns_integer(tmp_path, built_fixtures):
    fixture_dir, _ = built_fixtures
    db_path = _load_fixture_db(tmp_path, fixture_dir / "clean_small.csv", CLEAN_FIELDS)
    intent = _intent(
        measure={"kind": "field", "field_id": "amount", "aggregation": "count"}
    )
    plan = build_query(intent, _catalog(CLEAN_FIELDS))

    result = run_query(db_path, plan, timeout_seconds=15, max_result_rows=500)

    assert result.columns[0].data_type == "integer"
    # count 统计 amount 非空：clean_small 中 A008 amount 为 '0.00'（非空），共 8
    assert int(result.rows[0][0]) == 8


# ---------- 截断：500 / 501 ----------


def test_500_rows_not_truncated(tmp_path, built_fixtures):
    fixture_dir, _ = built_fixtures
    db_path = _load_fixture_db(tmp_path, fixture_dir / "boundary_500.csv", BOUNDARY_FIELDS)
    plan = build_query(_intent(measure={"kind": "rows"}), _catalog(BOUNDARY_FIELDS))

    result = run_query(db_path, plan, timeout_seconds=15, max_result_rows=500)

    assert result.row_count == 500
    assert result.total_row_count == 500
    assert result.truncated is False
    assert len(result.rows) == 500


def test_501_rows_truncated_to_500_and_total_correct(tmp_path, built_fixtures):
    fixture_dir, _ = built_fixtures
    db_path = _load_fixture_db(tmp_path, fixture_dir / "boundary_501.csv", BOUNDARY_FIELDS)
    plan = build_query(_intent(measure={"kind": "rows"}), _catalog(BOUNDARY_FIELDS))

    result = run_query(db_path, plan, timeout_seconds=15, max_result_rows=500)

    assert result.row_count == 500
    assert result.total_row_count == 501
    assert result.truncated is True
    assert len(result.rows) == 500
    # 保留前 500 行，最后一行是 R0500；R0501 被丢弃
    assert result.rows[-1][0] == "R0500"


# ---------- 0 行结果 ----------


def test_empty_result_when_no_rows_match(tmp_path, built_fixtures):
    fixture_dir, _ = built_fixtures
    db_path = _load_fixture_db(tmp_path, fixture_dir / "clean_small.csv", CLEAN_FIELDS)
    intent = _intent(
        measure={"kind": "rows"},
        filters=[{"field_id": "status", "op": "eq", "value": "nonexistent"}],
    )
    plan = build_query(intent, _catalog(CLEAN_FIELDS))

    result = run_query(db_path, plan, timeout_seconds=15, max_result_rows=500)

    assert result.row_count == 0
    assert result.empty is True
    assert result.total_row_count == 0
    assert result.rows == ()
    assert result.truncated is False


# ---------- 结果哈希 ----------


def test_result_hash_is_deterministic_across_runs(tmp_path, built_fixtures):
    fixture_dir, _ = built_fixtures
    db_path = _load_fixture_db(tmp_path, fixture_dir / "clean_small.csv", CLEAN_FIELDS)
    plan = build_query(_intent(), _catalog(CLEAN_FIELDS))

    r1 = run_query(db_path, plan, timeout_seconds=15, max_result_rows=500)
    r2 = run_query(db_path, plan, timeout_seconds=15, max_result_rows=500)

    assert r1.result_hash == r2.result_hash


def test_result_hash_changes_when_data_differs(tmp_path, built_fixtures):
    fixture_dir, _ = built_fixtures
    db_path = _load_fixture_db(tmp_path, fixture_dir / "clean_small.csv", CLEAN_FIELDS)
    plan_all = build_query(_intent(measure={"kind": "rows"}), _catalog(CLEAN_FIELDS))
    intent_paid = _intent(
        measure={"kind": "rows"},
        filters=[{"field_id": "status", "op": "eq", "value": "paid"}],
    )
    plan_paid = build_query(intent_paid, _catalog(CLEAN_FIELDS))

    r_all = run_query(db_path, plan_all, timeout_seconds=15, max_result_rows=500)
    r_paid = run_query(db_path, plan_paid, timeout_seconds=15, max_result_rows=500)

    assert r_all.result_hash != r_paid.result_hash
    # clean_small 中 7 行 paid（A004 为 refunded）
    assert r_paid.total_row_count == 7


def test_build_result_view_caps_rows_and_hash_excludes_beyond_max():
    """哈希只覆盖前 max_result_rows 行：改第 501 行的值，哈希不变。"""
    cols = [OutputColumn("a", None, None, "integer")]
    rows_600 = [[i] for i in range(600)]

    r = build_result_view(cols, rows_600, total_row_count=600, max_result_rows=500, elapsed_ms=1)
    assert r.row_count == 500
    assert r.truncated is True

    # 改第 501 行（index 500，在保留范围外）→ 哈希不变
    modified_tail = [list(x) for x in rows_600]
    modified_tail[500][0] = 999999
    r_tail = build_result_view(
        cols, modified_tail, total_row_count=600, max_result_rows=500, elapsed_ms=1
    )
    assert r_tail.result_hash == r.result_hash

    # 改第 500 行（index 499，在保留范围内）→ 哈希变化
    modified_kept = [list(x) for x in rows_600]
    modified_kept[499][0] = 999999
    r_kept = build_result_view(
        cols, modified_kept, total_row_count=600, max_result_rows=500, elapsed_ms=1
    )
    assert r_kept.result_hash != r.result_hash


def test_result_hash_includes_total_row_count():
    cols = [OutputColumn("a", None, None, "integer")]
    rows = [[1]]
    r1 = build_result_view(cols, rows, total_row_count=1, max_result_rows=500, elapsed_ms=1)
    r2 = build_result_view(cols, rows, total_row_count=2, max_result_rows=500, elapsed_ms=1)
    assert r1.result_hash != r2.result_hash


def test_result_hash_independent_of_elapsed_ms():
    cols = [OutputColumn("a", None, None, "integer")]
    rows = [[1]]
    r1 = build_result_view(cols, rows, total_row_count=1, max_result_rows=500, elapsed_ms=1)
    r2 = build_result_view(cols, rows, total_row_count=1, max_result_rows=500, elapsed_ms=9999)
    assert r1.result_hash == r2.result_hash


# ---------- 超时：无部分成功 ----------


def test_timeout_raises_worker_error_with_no_partial_result(tmp_path, built_fixtures):
    """构造只读连接放行但极慢的查询：4 次自交叉连接 + 逐行 WHERE（501^4 ≈ 630 亿行，
    自然跑完需数分钟），验证超时后抛 WorkerError(kind=timeout) 且不返回部分结果。"""
    fixture_dir, _ = built_fixtures
    db_path = _load_fixture_db(tmp_path, fixture_dir / "boundary_501.csv", BOUNDARY_FIELDS)
    slow_sql = (
        f'SELECT count(*) FROM "{TABLE}" AS a, '
        f'"{TABLE}" AS b, "{TABLE}" AS c, "{TABLE}" AS d '
        f"WHERE a.c_0 IS NOT NULL OR b.c_0 IS NOT NULL "
        f"OR c.c_0 IS NOT NULL OR d.c_0 IS NOT NULL"
    )
    plan = QueryPlan(
        dataset_id=DATASET_ID,
        internal_table_name=TABLE,
        data_sql=slow_sql,
        data_params=(),
        count_sql=f'SELECT count(*) FROM "{TABLE}"',
        count_params=(),
        output_columns=(OutputColumn("c", None, None, "integer"),),
    )

    t0 = time.perf_counter()
    with pytest.raises(WorkerError) as exc_info:
        run_query(db_path, plan, timeout_seconds=2, max_result_rows=500)
    elapsed = time.perf_counter() - t0

    assert exc_info.value.kind == "timeout"
    # 若进程树未被杀掉、让查询自然跑完，耗时会远超此上限（4 路交叉连接需数分钟）
    assert elapsed < 12


# ---------- DP-006/DG-007 user_limit 回归测试 ----------


class TestUserLimitInResultView:
    """验证 build_result_view 的 user_limit 参数：裁剪探测行、区分截断语义。"""

    def _cols(self):
        return [OutputColumn("a", None, None, "integer")]

    def test_user_limit_none_keeps_default_behavior(self):
        """user_limit=None 时保持原有 500 行上限和截断逻辑。"""
        rows = [[i] for i in range(600)]
        r = build_result_view(self._cols(), rows, total_row_count=600, max_result_rows=500, elapsed_ms=1)
        assert r.row_count == 500
        assert r.truncated is True

    def test_user_limit_3_caps_at_3(self):
        """user_limit=3 时只保留 3 行，探测行（第 4 行）不展示。"""
        rows = [[i] for i in range(4)]  # 模拟 3+1 探测行
        r = build_result_view(self._cols(), rows, total_row_count=30, max_result_rows=500, elapsed_ms=1, user_limit=3)
        assert r.row_count == 3
        assert len(r.rows) == 3
        # 第 4 行（探测行）不在结果中
        assert all(row[0] != 3 for row in r.rows)

    def test_user_limit_3_truncated_when_probe_extras(self):
        """user_limit=3 且探测行存在（4 行）→ truncated=True。"""
        rows = [[i] for i in range(4)]
        r = build_result_view(self._cols(), rows, total_row_count=30, max_result_rows=500, elapsed_ms=1, user_limit=3)
        assert r.truncated is True

    def test_user_limit_3_not_truncated_when_exact(self):
        """user_limit=3 且只有 3 行（无探测多余行）→ truncated=False。"""
        rows = [[i] for i in range(3)]
        r = build_result_view(self._cols(), rows, total_row_count=3, max_result_rows=500, elapsed_ms=1, user_limit=3)
        assert r.row_count == 3
        assert r.truncated is False

    def test_user_limit_1_single_row(self):
        """user_limit=1 时只保留 1 行。"""
        rows = [[1], [2]]  # 1+1 探测行
        r = build_result_view(self._cols(), rows, total_row_count=10, max_result_rows=500, elapsed_ms=1, user_limit=1)
        assert r.row_count == 1
        assert r.truncated is True

    def test_user_limit_10_exact_boundary(self):
        """user_limit=10 且恰好 10 行 → truncated=False。"""
        rows = [[i] for i in range(10)]
        r = build_result_view(self._cols(), rows, total_row_count=10, max_result_rows=500, elapsed_ms=1, user_limit=10)
        assert r.row_count == 10
        assert r.truncated is False

    def test_user_limit_500_boundary(self):
        """user_limit=500 且 501 探测行 → truncated=True, row_count=500。"""
        rows = [[i] for i in range(501)]
        r = build_result_view(self._cols(), rows, total_row_count=600, max_result_rows=500, elapsed_ms=1, user_limit=500)
        assert r.row_count == 500
        assert r.truncated is True

    def test_user_limit_empty_result(self):
        """user_limit 有值但 0 行结果 → empty=True, truncated=False。"""
        rows = []
        r = build_result_view(self._cols(), rows, total_row_count=0, max_result_rows=500, elapsed_ms=1, user_limit=3)
        assert r.row_count == 0
        assert r.empty is True
        assert r.truncated is False

    def test_user_limit_hash_excludes_probe_row(self):
        """探测行（第 user_limit+1 行）不进入哈希。"""
        cols = self._cols()
        rows_4 = [[i] for i in range(4)]
        r1 = build_result_view(cols, rows_4, total_row_count=30, max_result_rows=500, elapsed_ms=1, user_limit=3)
        # 修改探测行的值
        rows_4_mod = [[0], [1], [2], [999]]
        r2 = build_result_view(cols, rows_4_mod, total_row_count=30, max_result_rows=500, elapsed_ms=1, user_limit=3)
        assert r1.result_hash == r2.result_hash

    def test_user_limit_distinct_from_system_truncation(self):
        """user_limit 截断与系统截断语义区分：user_limit 有值时用探测行判定。"""
        cols = self._cols()
        rows = [[i] for i in range(501)]
        # 系统截断：探测行判定（len(rows) > max_result_rows）
        r_sys = build_result_view(cols, rows, total_row_count=600, max_result_rows=500, elapsed_ms=1)
        assert r_sys.truncated is True
        # 用户截断：探测行存在（len(rows) > user_limit）
        r_user = build_result_view(cols, rows, total_row_count=600, max_result_rows=500, elapsed_ms=1, user_limit=3)
        assert r_user.truncated is True
        assert r_user.row_count == 3
        assert r_sys.row_count == 500


# ---------- 聚合查询截断口径修复（DEC-20261209-64，TDD 先红后绿） ----------
# 根因：系统截断曾以 total_row_count > max_result_rows 判定，而聚合查询的
# count_sql 数的是「过滤后原始行数」而非结果行数，导致未截断的聚合结果被误标
# 截断（假截断）。修复后统一以 data_sql 的 501 探测行为准（结果行口径）。


def test_aggregate_small_result_not_truncated_despite_large_total():
    """6 行聚合结果即便 count_sql 总数为 60000，也不得标截断（假截断修复）。"""
    cols = [
        OutputColumn("cat", None, None, "text"),
        OutputColumn("s", None, None, "real"),
    ]
    rows = [["c%d" % i, float(i)] for i in range(6)]
    r = build_result_view(
        cols, rows, total_row_count=60000, max_result_rows=500, elapsed_ms=1
    )
    assert r.row_count == 6
    assert r.total_row_count == 60000
    assert r.truncated is False


def test_aggregate_probe_row_marks_truncated():
    """聚合结果超过 500 组：501 探测行存在 → 真截断，truncated=True。"""
    cols = [OutputColumn("cat", None, None, "text")]
    rows = [["c%d" % i] for i in range(501)]
    r = build_result_view(
        cols, rows, total_row_count=60000, max_result_rows=500, elapsed_ms=1
    )
    assert r.row_count == 500
    assert r.truncated is True


def test_system_truncation_probe_boundary():
    """系统截断边界：恰好 500 行 → False；501 行 → True（total 不参与判定）。"""
    cols = [OutputColumn("a", None, None, "integer")]
    r500 = build_result_view(
        cols, [[i] for i in range(500)],
        total_row_count=500, max_result_rows=500, elapsed_ms=1,
    )
    assert r500.truncated is False
    r501 = build_result_view(
        cols, [[i] for i in range(501)],
        total_row_count=100000, max_result_rows=500, elapsed_ms=1,
    )
    assert r501.row_count == 500
    assert r501.truncated is True


def test_grouped_query_not_truncated_when_groups_fit(tmp_path, built_fixtures):
    """聚合假截断回归（真实执行链路）：GROUP BY 仅 1 组、count_sql 数原始 501 行
    → 不得标截断。"""
    fixture_dir, _ = built_fixtures
    db_path = _load_fixture_db(tmp_path, fixture_dir / "boundary_501.csv", BOUNDARY_FIELDS)
    plan = QueryPlan(
        dataset_id=DATASET_ID,
        internal_table_name=TABLE,
        data_sql=(
            f'SELECT substr("c_0", 1, 1) AS g, count(*) AS n '
            f'FROM "{TABLE}" GROUP BY g LIMIT 501'
        ),
        data_params=(),
        count_sql=f'SELECT count(*) FROM "{TABLE}"',
        count_params=(),
        output_columns=(
            OutputColumn("g", None, None, "text"),
            OutputColumn("n", None, None, "integer"),
        ),
    )

    result = run_query(db_path, plan, timeout_seconds=15, max_result_rows=500)

    assert result.row_count == 1  # R0001~R0501 共 1 个分组
    assert result.total_row_count == 501  # count_sql 原始行数口径不变
    assert result.truncated is False  # 假截断修复核心断言


def test_grouped_query_truncated_when_groups_exceed_cap(tmp_path, built_fixtures):
    """聚合结果 501 组超过 500 上限 → 真截断（501 探测行判定）。"""
    fixture_dir, _ = built_fixtures
    db_path = _load_fixture_db(tmp_path, fixture_dir / "boundary_501.csv", BOUNDARY_FIELDS)
    plan = QueryPlan(
        dataset_id=DATASET_ID,
        internal_table_name=TABLE,
        data_sql=(
            f'SELECT "c_0" AS g, count(*) AS n '
            f'FROM "{TABLE}" GROUP BY g LIMIT 501'
        ),
        data_params=(),
        count_sql=f'SELECT count(*) FROM "{TABLE}"',
        count_params=(),
        output_columns=(
            OutputColumn("g", None, None, "text"),
            OutputColumn("n", None, None, "integer"),
        ),
    )

    result = run_query(db_path, plan, timeout_seconds=15, max_result_rows=500)

    assert result.row_count == 500
    assert result.truncated is True
