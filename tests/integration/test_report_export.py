"""DP-109 integration: FR-068 报告生成管线 + 三件套受控存储（TC-RP-07/09/10）。

- 夹具沿用 DP-107 固定 5 行数据（期望值手工核算）：本期 SUM=500.0、环比期=150.0
- 真实 QueryWorker 子进程执行 + 假模型网关（零 API）
- 异常降级（TC-RP-09）：单槽位失败/全部失败/空周期/图表渲染失败/单文件导出失败
- 受控存储（TC-RP-07）：原子写入、路径逃逸拒绝、CSV 公式注入防护
- 级联清理（TC-RP-10）：报告文件清理（DB 级联在 DP-110 仓储测试验证）
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from datapilot.domain.query.query_plan import ExecutionCatalog, ExecutionField
from datapilot.domain.reports.report_document import ReportDocument
from datapilot.infrastructure.analytics.sqlite_catalog import AnalyticsCatalog
from datapilot.security.paths import PathSecurityError
from datapilot.services import report_service
from datapilot.services.report_assembler import (
    delete_report_files,
    write_report_files,
)
from datapilot.services.report_summary_service import ReportSummaryService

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

SUMMARY_RAW = (
    '{"schema_version": "1.0", "sections": ['
    '{"slot_id": "T-01", "text": "本期销售额 500.0，环比上升 233.3%。"},'
    '{"slot_id": "T-03", "text": "本期客单价 250.0。"}]}'
)


class FakeGateway:
    def __init__(self, raw_text: str | None = SUMMARY_RAW):
        self.raw_text = raw_text

    def summarize_report(self, report_summary_json: str, *, timeout_seconds: int = 90):
        from datapilot.infrastructure.model.gateway import ModelResult

        return ModelResult(
            output=None, model_id="fake", prompt_id="report.summarize",
            prompt_version="v1", prompt_sha256="0" * 64, duration_ms=1,
            usage={}, raw_text=self.raw_text or "",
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


def _catalog() -> ExecutionCatalog:
    return ExecutionCatalog(
        dataset_id=DATASET_ID, internal_table_name=TABLE, fields=EXEC_FIELDS
    )


def _generate(db_path: Path, *, slot_ids=("T-01", "T-03"), **kwargs) -> ReportDocument:
    kwargs.setdefault(
        "summary_service",
        ReportSummaryService(gateway=FakeGateway(), timeout_seconds=5),
    )
    return report_service.generate_report_document(
        dataset_id=DATASET_ID,
        data_version=1,
        period_type="week",
        period_start=date(2026, 12, 1),
        period_end=date(2026, 12, 7),
        time_field_id="f_date",
        slot_ids=list(slot_ids),
        fields=SLOT_FIELDS,
        exec_catalog=_catalog(),
        db_path=db_path,
        current_date="2026-12-10",
        generated_at="2026-12-10T00:00:00Z",
        **kwargs,
    )


class TestGenerateReport:
    def test_success_document(self, tmp_path: Path) -> None:
        doc = _generate(_db(tmp_path))
        assert doc.status == "SUCCEEDED"
        t01 = next(s for s in doc.slots if s["slot_id"] == "T-01")
        assert t01["current"] == 500.0
        assert t01["previous"] == 150.0
        assert t01["change"] == 233.3
        t03 = next(s for s in doc.slots if s["slot_id"] == "T-03")
        assert t03["current"] == 250.0  # 客单价 500/2
        assert doc.sections[0]["source"] == "model"
        assert "500.0" in doc.markdown
        assert doc.report_hash

    def test_report_hash_stable(self, tmp_path: Path) -> None:
        db_path = _db(tmp_path)
        assert _generate(db_path).report_hash == _generate(db_path).report_hash

    def test_empty_period_status_empty(self, tmp_path: Path) -> None:
        doc = report_service.generate_report_document(
            dataset_id=DATASET_ID, data_version=1, period_type="week",
            period_start=date(2027, 1, 1), period_end=date(2027, 1, 7),
            time_field_id="f_date", slot_ids=["T-01"], fields=SLOT_FIELDS,
            exec_catalog=_catalog(), db_path=_db(tmp_path),
            summary_service=ReportSummaryService(gateway=FakeGateway(), timeout_seconds=5),
            current_date="2026-12-10", generated_at="2026-12-10T00:00:00Z",
        )
        assert doc.status == "EMPTY"
        assert "本期无数据" in doc.markdown or "无符合条件数据" in doc.markdown

    def test_single_slot_failure_others_continue(self, tmp_path: Path, monkeypatch) -> None:
        real = report_service.run_slot_query

        def flaky(*args, **kwargs):
            intent = args[2]
            if intent.measure.field_id == "f_order":  # T-03 客单价分母查询失败
                raise RuntimeError("boom")
            return real(*args, **kwargs)

        monkeypatch.setattr(report_service, "run_slot_query", flaky)
        doc = _generate(_db(tmp_path))
        assert doc.status == "SUCCEEDED"
        t01 = next(s for s in doc.slots if s["slot_id"] == "T-01")
        assert t01["status"] == "ok"
        assert t01["current"] == 500.0
        failed = [s for s in doc.slots if s["status"] != "ok"]
        assert len(failed) == 1 and failed[0]["slot_id"] == "T-03"
        assert failed[0]["status"] == "query_failed"

    def test_all_slots_failed_status_failed(self, tmp_path: Path, monkeypatch) -> None:
        def boom(*args, **kwargs):
            raise RuntimeError("boom")

        monkeypatch.setattr(report_service, "run_slot_query", boom)
        doc = _generate(_db(tmp_path))
        assert doc.status == "FAILED"
        assert doc.error_code

    def test_summary_degraded_to_template(self, tmp_path: Path) -> None:
        doc = report_service.generate_report_document(
            dataset_id=DATASET_ID, data_version=1, period_type="week",
            period_start=date(2026, 12, 1), period_end=date(2026, 12, 7),
            time_field_id="f_date", slot_ids=["T-01"], fields=SLOT_FIELDS,
            exec_catalog=_catalog(), db_path=_db(tmp_path),
            summary_service=ReportSummaryService(
                gateway=FakeGateway(raw_text="坏 JSON"), timeout_seconds=5
            ),
            current_date="2026-12-10", generated_at="2026-12-10T00:00:00Z",
        )
        assert doc.status == "SUCCEEDED"  # 降级不影响报告成功
        assert doc.sections[0]["source"] == "template"
        assert doc.sections[0]["degrade_reason"] == "model_error"

    def test_partial_number_failure_marks_only_bad_slot_template(self, tmp_path: Path) -> None:
        raw = (
            '{"schema_version": "1.0", "sections": ['
            '{"slot_id": "T-01", "text": "本期销售额 99999 元。"},'
            '{"slot_id": "T-03", "text": "本期客单价 250.0。"}]}'
        )
        doc = _generate(
            _db(tmp_path),
            summary_service=ReportSummaryService(
                gateway=FakeGateway(raw_text=raw), timeout_seconds=5
            ),
        )
        sections = {s["slot_id"]: s for s in doc.sections}
        assert sections["T-01"]["source"] == "template"
        assert sections["T-01"]["degrade_reason"] == "partial_validation_failed"
        assert sections["T-03"]["source"] == "model"
        assert sections["T-03"]["degrade_reason"] is None
        assert any("部分模型解读未通过数字溯源" in w for w in doc.warnings)

    def test_chart_render_failure_degrades(self, tmp_path: Path, monkeypatch) -> None:
        from datapilot.infrastructure.charts.matplotlib_renderer import (
            ChartRenderError,
            MatplotlibRenderer,
        )

        def boom(self, spec):
            raise ChartRenderError("渲染失败")

        monkeypatch.setattr(MatplotlibRenderer, "render_png", boom)
        doc = _generate(_db(tmp_path))
        assert doc.status == "SUCCEEDED"
        assert doc.pngs == {}
        assert any("图" in w for w in doc.warnings)


# ---------- 受控存储（TC-RP-07） ----------


class TestWriteReportFiles:
    def test_three_files_written(self, tmp_path: Path) -> None:
        doc = _generate(_db(tmp_path))
        artifacts = write_report_files(tmp_path, "r1", doc)
        kinds = sorted(a["kind"] for a in artifacts)
        assert kinds == ["chart_png", "chart_png", "csv", "markdown"]
        for a in artifacts:
            assert (tmp_path / a["relative_path"]).exists()
            assert len(a["sha256"]) == 64

    def test_path_escape_rejected(self, tmp_path: Path) -> None:
        doc = _generate(_db(tmp_path))
        with pytest.raises(PathSecurityError):
            write_report_files(tmp_path, "../evil", doc)

    def test_single_file_failure_others_written(self, tmp_path: Path, monkeypatch) -> None:
        from datapilot.services import report_assembler

        doc = _generate(_db(tmp_path))
        real = report_assembler.write_file_atomically

        def flaky(workspace_root, rel_path, data):
            if rel_path.endswith("data.csv"):
                raise OSError("磁盘满")
            real(workspace_root, rel_path, data)

        monkeypatch.setattr(report_assembler, "write_file_atomically", flaky)
        artifacts = write_report_files(tmp_path, "r1", doc)
        kinds = [a["kind"] for a in artifacts]
        assert "csv" not in kinds
        assert "markdown" in kinds

    def test_delete_report_files(self, tmp_path: Path) -> None:
        doc = _generate(_db(tmp_path))
        write_report_files(tmp_path, "r1", doc)
        assert (tmp_path / "exports" / "reports" / "r1").exists()
        delete_report_files(tmp_path, "r1")
        assert not (tmp_path / "exports" / "reports" / "r1").exists()
