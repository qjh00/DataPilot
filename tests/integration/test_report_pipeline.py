"""DP-107 integration: FR-068 槽位查询编排（TC-RP-04，BR-114/117）。

范围：程序构造槽位 intent → QueryBuilder（参数化）→ QueryPolicy（AST 白名单）
→ QueryWorker（只读子进程）全安全链复用验证。

- 夹具为固定 5 行数据（内容/顺序固定、无随机），期望值手工核算：
    A1 2026-11-25 qty=2 amount=100.0 refund=1.0   （环比期 11-24~11-30）
    A2 2026-11-30 qty=1 amount=50.0  refund=0.0   （环比期）
    A3 2026-12-01 qty=3 amount=200.0 refund=2.0   （本期 12-01~12-07）
    A4 2026-12-07 qty=4 amount=300.0 refund=1.0   （本期）
    A5 2026-12-15 qty=5 amount=999.0 refund=9.0   （两期之外）
- 期望：本期 SUM(amount)=500.0；环比期=150.0；本期 COUNT_DISTINCT(order)=2；
  客单价=500/2=250；趋势=[(12-01,200.0),(12-07,300.0)]。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from datapilot.domain.query.query_plan import (
    ExecutionCatalog,
    ExecutionField,
    QueryBuildError,
    QueryPlan,
)
from datapilot.domain.reports.slot_matching import ReportSlot, match_slots
from datapilot.infrastructure.analytics.sqlite_catalog import AnalyticsCatalog
from datapilot.services import report_service
from datapilot.services.query_builder import build_query
from datapilot.worker.worker_client import WorkerError

DATASET_ID = "ds_report"
TABLE = "ds_0123456789abcdef0123456789abcdef"

EXEC_FIELDS = (
    ExecutionField("f_order", "c_0", "text", 0),
    ExecutionField("f_date", "c_1", "date", 1),
    ExecutionField("f_qty", "c_2", "integer", 2),
    ExecutionField("f_amount", "c_3", "real", 3),
    ExecutionField("f_refund", "c_4", "real", 4),
)

SLOT_FIELDS = [
    {"id": "f_order", "source_name": "订单编号", "effective_type": "text"},
    {"id": "f_date", "source_name": "日期", "effective_type": "date"},
    {"id": "f_qty", "source_name": "数量", "effective_type": "integer"},
    {"id": "f_amount", "source_name": "实付金额", "effective_type": "real"},
    {"id": "f_refund", "source_name": "退货数量", "effective_type": "real"},
]

FIXTURE_ROWS = [
    ("A1", "2026-11-25", "2", "100.0", "1.0"),
    ("A2", "2026-11-30", "1", "50.0", "0.0"),
    ("A3", "2026-12-01", "3", "200.0", "2.0"),
    ("A4", "2026-12-07", "4", "300.0", "1.0"),
    ("A5", "2026-12-15", "5", "999.0", "9.0"),
]

CURRENT = (date(2026, 12, 1), date(2026, 12, 7))
COMPARISON = (date(2026, 11, 24), date(2026, 11, 30))
TIME_FIELD = "f_date"


def _catalog() -> ExecutionCatalog:
    return ExecutionCatalog(
        dataset_id=DATASET_ID, internal_table_name=TABLE, fields=EXEC_FIELDS
    )


def _db(tmp_path: Path) -> Path:
    db_path = tmp_path / "analytics.db"
    cat = AnalyticsCatalog(db_path)
    conn = cat.connect()
    try:
        cat.create_table(conn, TABLE, len(EXEC_FIELDS))
        cat.insert_rows(conn, TABLE, [tuple(r) for r in FIXTURE_ROWS], len(EXEC_FIELDS))
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        conn.close()
    return db_path


def _slots() -> dict[str, ReportSlot]:
    return {s.slot_id: s for s in match_slots(SLOT_FIELDS)}


def _scalar(db_path: Path, intent) -> float | None:
    return report_service.execute_scalar(
        _catalog(), db_path, intent, timeout_seconds=15, max_result_rows=500
    )


# ---------- intent 构造（纯） ----------


class TestBuildSlotQueries:
    def test_simple_slot_single_query(self) -> None:
        slot = _slots()["T-01"]
        queries = report_service.build_slot_queries(
            slot, DATASET_ID, TIME_FIELD, *CURRENT, period="current"
        )
        assert len(queries) == 1
        q = queries[0]
        assert q.part == "value"
        assert q.intent.measure.kind == "field"
        assert q.intent.measure.field_id == "f_amount"
        assert q.intent.measure.aggregation == "sum"
        tr = q.intent.time_range
        assert (tr.kind, tr.field_id, tr.start, tr.end) == (
            "absolute", TIME_FIELD, "2026-12-01", "2026-12-07",
        )

    def test_ratio_slot_two_queries(self) -> None:
        slot = _slots()["T-03"]
        queries = report_service.build_slot_queries(
            slot, DATASET_ID, TIME_FIELD, *COMPARISON, period="comparison"
        )
        assert [q.part for q in queries] == ["numerator", "denominator"]
        assert queries[0].intent.measure.aggregation == "sum"
        assert queries[1].intent.measure.aggregation == "count_distinct"
        assert queries[1].intent.measure.field_id == "f_order"

    def test_trend_query_groups_by_day(self) -> None:
        slot = _slots()["T-01"]
        queries = report_service.build_trend_queries(
            slot, DATASET_ID, TIME_FIELD, *CURRENT
        )
        assert len(queries) == 1
        intent = queries[0].intent
        assert [d.field_id for d in intent.dimensions] == [TIME_FIELD]
        assert intent.order_by[0].target == "dimension"


class TestParamBinding:
    def test_dates_bound_not_inlined(self) -> None:
        slot = _slots()["T-01"]
        q = report_service.build_slot_queries(
            slot, DATASET_ID, TIME_FIELD, *CURRENT, period="current"
        )[0]
        plan = build_query(q.intent, _catalog())
        assert "2026-12-01" not in plan.data_sql  # 绑定参数，值不进 SQL 字符串
        assert "2026-12-07" not in plan.data_sql
        assert set(plan.data_params) >= {"2026-12-01", "2026-12-07"}


# ---------- 端到端执行（真实 QueryWorker 子进程） ----------


class TestExecutePipeline:
    def test_current_and_comparison_values(self, tmp_path: Path) -> None:
        db_path = _db(tmp_path)
        slot = _slots()["T-01"]
        (cq,) = report_service.build_slot_queries(
            slot, DATASET_ID, TIME_FIELD, *CURRENT, period="current"
        )
        (pq,) = report_service.build_slot_queries(
            slot, DATASET_ID, TIME_FIELD, *COMPARISON, period="comparison"
        )
        assert _scalar(db_path, cq.intent) == 500.0
        assert _scalar(db_path, pq.intent) == 150.0
        assert report_service.change_pct(500.0, 150.0) == 233.3

    def test_ratio_slot_values(self, tmp_path: Path) -> None:
        db_path = _db(tmp_path)
        slot = _slots()["T-03"]
        queries = report_service.build_slot_queries(
            slot, DATASET_ID, TIME_FIELD, *CURRENT, period="current"
        )
        values = {q.part: _scalar(db_path, q.intent) for q in queries}
        assert values["numerator"] == 500.0
        assert values["denominator"] == 2.0
        assert report_service.compute_slot_value(slot, values) == 250.0

    def test_trend_series(self, tmp_path: Path) -> None:
        db_path = _db(tmp_path)
        slot = _slots()["T-01"]
        (tq,) = report_service.build_trend_queries(
            slot, DATASET_ID, TIME_FIELD, *CURRENT
        )
        series = report_service.execute_series(
            _catalog(), db_path, tq.intent, timeout_seconds=15, max_result_rows=500
        )
        assert series == [("2026-12-01", 200.0), ("2026-12-07", 300.0)]

    def test_empty_period_returns_none(self, tmp_path: Path) -> None:
        db_path = _db(tmp_path)
        slot = _slots()["T-01"]
        (q,) = report_service.build_slot_queries(
            slot, DATASET_ID, TIME_FIELD, date(2027, 1, 1), date(2027, 1, 7),
            period="current",
        )
        assert _scalar(db_path, q.intent) is None


# ---------- 安全边界（BR-117） ----------


class TestSecurityBoundary:
    def test_malicious_field_id_rejected_before_execution(self, tmp_path: Path) -> None:
        db_path = _db(tmp_path)
        evil = ReportSlot(
            slot_id="T-01", name="销售额", kind="simple", matched=True,
            field_mapping={"amount": "f_amount; DROP TABLE " + TABLE}, missing_roles=(),
        )
        (q,) = report_service.build_slot_queries(
            evil, DATASET_ID, TIME_FIELD, *CURRENT, period="current"
        )
        with pytest.raises(QueryBuildError):
            report_service.execute_scalar(
                _catalog(), db_path, q.intent, timeout_seconds=15, max_result_rows=500
            )
        # 表仍在、行数不丢
        cat = AnalyticsCatalog(db_path)
        conn = cat.connect()
        try:
            count = conn.execute(f'SELECT COUNT(*) FROM "{TABLE}"').fetchone()[0]
        finally:
            conn.close()
        assert count == 5

    def test_policy_runs_in_report_path(self, tmp_path: Path, monkeypatch) -> None:
        """执行路径必须过 QueryPolicy：伪造危险计划 → PolicyViolation 而非执行。"""
        db_path = _db(tmp_path)
        slot = _slots()["T-01"]
        (q,) = report_service.build_slot_queries(
            slot, DATASET_ID, TIME_FIELD, *CURRENT, period="current"
        )
        dangerous = QueryPlan(
            dataset_id=DATASET_ID,
            internal_table_name=TABLE,
            data_sql=f'DROP TABLE "{TABLE}"',
            data_params={},
            count_sql=f'SELECT COUNT(*) FROM "{TABLE}"',
            count_params={},
            output_columns=(),
            probe_limit=501,
        )
        monkeypatch.setattr(report_service, "build_query", lambda *a, **k: dangerous)
        with pytest.raises(report_service.QueryPolicyViolation):
            report_service.execute_scalar(
                _catalog(), db_path, q.intent, timeout_seconds=15, max_result_rows=500
            )

    def test_worker_timeout_surfaces(self, tmp_path: Path, monkeypatch) -> None:
        db_path = _db(tmp_path)
        slot = _slots()["T-01"]
        (q,) = report_service.build_slot_queries(
            slot, DATASET_ID, TIME_FIELD, *CURRENT, period="current"
        )
        def _timeout(*a, **k):
            raise WorkerError("查询执行超时", kind="timeout")
        monkeypatch.setattr(report_service, "run_query", _timeout)
        with pytest.raises(WorkerError) as exc:
            report_service.execute_scalar(
                _catalog(), db_path, q.intent, timeout_seconds=15, max_result_rows=500
            )
        assert exc.value.kind == "timeout"
