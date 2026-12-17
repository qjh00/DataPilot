"""DP-135：趋势结果元数据、默认折线与截断口径。"""

from __future__ import annotations

import json
from types import SimpleNamespace

from datapilot.domain.query.query_plan import OutputColumn
from datapilot.domain.results.chart_spec import build_chart_spec
from datapilot.domain.results.result_view import (
    ColumnMeta,
    ResultView,
    compute_result_hash,
    compute_result_hash_v2,
)
from datapilot.services.analysis_orchestrator import AnalysisOrchestrator
from datapilot.infrastructure.exports.csv_exporter import export as export_csv
from datapilot.infrastructure.exports.markdown_evidence_exporter import (
    export as export_markdown,
)
from datapilot.services.result_service import build_result_view


def test_output_columns_survive_worker_and_json_roundtrip():
    plan_columns = (
        OutputColumn("trade_date", "trade_date", None, "text", "time_period", "month"),
        OutputColumn("sum_amount", "amount", "sum", "real"),
    )
    result = build_result_view(
        plan_columns,
        [("2026-01", 10.0), ("2026-02", 20.0)],
        total_row_count=100,
        max_result_rows=500,
        elapsed_ms=3,
    )
    assert result.columns[0].semantic == "time_period"
    assert result.columns[0].time_grain == "month"
    assert result.columns[0].source_field_id == "trade_date"

    data = result.to_dict()
    assert "source_field_id" in data["columns"][0]
    restored = ResultView.from_dict(data)
    assert restored.columns == result.columns
    assert restored.result_hash == result.result_hash


def test_legacy_result_json_without_semantic_still_loads():
    legacy = _trend_result("month", [("2026-01", 1), ("2026-02", 2)]).to_dict()
    for column in legacy["columns"]:
        column.pop("semantic", None)
        column.pop("time_grain", None)
    restored = ResultView.from_dict(legacy)
    assert restored.columns[0].semantic is None
    assert restored.columns[0].time_grain is None


def test_ordinary_result_column_shape_and_legacy_hash_vectors_stay_stable():
    columns = [ColumnMeta("channel", "text"), ColumnMeta("sum_amount", "real")]
    rows = [("自然搜索", 12.5)]
    metadata = {
        "row_count_semantics_version": 2,
        "matched_row_count": 1,
        "answer_total_row_count": 1,
        "truncation_reason": None,
        "user_limit": None,
    }
    assert [column.to_dict() for column in columns] == [
        {"name": "channel", "data_type": "text"},
        {"name": "sum_amount", "data_type": "real"},
    ]
    assert compute_result_hash(columns, rows, 1, False) == (
        "64f240b06a3b9f3adb6bb4899bee88418cfe30248ee0fe26aa9ff1c5c78f9e40"
    )
    assert compute_result_hash_v2(columns, rows, 1, False, metadata) == (
        "3b2e66a5f2b92c7bda6577e12b2b2d9a28e4790699b19ba0369f957baaca64b6"
    )


def _trend_result(grain: str, rows) -> ResultView:
    key_type = "date" if grain == "week" else "text"
    return ResultView(
        columns=(
            ColumnMeta("trade_date", key_type, "time_period", grain),
            ColumnMeta("sum_amount", "real"),
        ),
        rows=tuple(rows),
        row_count=len(rows),
        total_row_count=len(rows),
        truncated=False,
        empty=False,
        result_hash="h" * 64,
        elapsed_ms=1,
    )


def test_month_and_quarter_text_periods_default_to_line():
    for grain, keys in (
        ("month", ["2026-01", "2026-02"]),
        ("quarter", ["2026-Q1", "2026-Q2"]),
        ("week", ["2025-12-29", "2026-01-05"]),
    ):
        spec = build_chart_spec(_trend_result(grain, [(keys[0], 1), (keys[1], 2)]))
        assert spec is not None
        assert spec.chart_type == "line"
        assert spec.x_column == "trade_date"
        expected_label = {"week": "自然周", "month": "自然月", "quarter": "自然季度"}[grain]
        assert expected_label in spec.title


def test_over_500_periods_keeps_answer_total_unknown():
    rows = [(f"2026-{i:02d}", float(i)) for i in range(500)]
    raw = ResultView(
        columns=(ColumnMeta("trade_date", "text", "time_period", "month"), ColumnMeta("sum_amount", "real")),
        rows=tuple(rows),
        row_count=500,
        total_row_count=501,
        truncated=True,
        empty=False,
        result_hash="h" * 64,
        elapsed_ms=1,
    )
    intent = SimpleNamespace(
        measure=SimpleNamespace(kind="field"), limit=None,
        dimensions=[SimpleNamespace(grain="month")],
    )
    orchestrator = object.__new__(AnalysisOrchestrator)
    state, row_count, total, truncated, data = orchestrator._normalize_result(
        intent, raw, plan=SimpleNamespace(joins=())
    )
    assert state.value == "SUCCEEDED"
    assert row_count == 500
    assert total == 500
    assert truncated is True
    assert data["matched_row_count"] == 501
    assert data["answer_total_row_count"] is None
    assert data["answer_total_known"] is False
    assert data["truncation_reason"] == "SYSTEM_LIMIT"
    assert data["columns"][0]["time_grain"] == "month"


def test_csv_keeps_stable_period_keys_and_markdown_documents_no_zero_fill():
    result = _trend_result("week", [("2025-12-29", 10.0), ("2026-01-05", 20.0)])
    result_dict = result.to_dict()
    csv_bytes = export_csv(result_dict).decode("utf-8-sig")
    assert "2025-12-29" in csv_bytes
    assert "2026-01-05" in csv_bytes
    assert "time_period" not in csv_bytes  # CSV 保持纯数据表，不塞元数据说明行

    run = {
        "id": "run-dp135", "state": "SUCCEEDED", "dataset_id": "ds",
        "data_version": 1, "started_at": "x", "completed_at": "x",
        "executed_sql": "SELECT 1", "prompt_id": "p", "prompt_version": "v14",
        "prompt_hash": "a" * 64, "error_code": None, "error_detail": None,
        "truncated": False, "row_count": 2, "total_row_count": 2,
        "duration_ms": 1, "matched_row_count": 2,
        "answer_total_row_count": 2, "answer_total_known": True,
    }
    run["intent_json"] = json.dumps({
        "time_range": {
            "kind": "relative", "field_id": "trade_date", "value": 30,
            "unit": "day", "anchor": "dataset_max_date",
        },
        "filters": [{"field_id": "channel", "op": "eq", "value": "tmall|`x"}],
    }, ensure_ascii=False)
    markdown = export_markdown(run, {"name": "订单"}, result_dict)
    assert "## 过滤与时间范围" in markdown
    assert "往前 30 day" in markdown
    assert "tmall\\|\\`x" in markdown
    assert "## 时间趋势口径" in markdown
    assert "自然周（周一日期）" in markdown
    assert "未返回的周期不补零" in markdown
    assert result.result_hash in markdown


def test_legacy_markdown_has_no_trend_section():
    result = _trend_result("month", [("2026-01", 1)]).to_dict()
    result["columns"][0].pop("semantic")
    result["columns"][0].pop("time_grain")
    run = {
        "id": "run-old", "state": "SUCCEEDED", "dataset_id": "ds",
        "data_version": 1, "started_at": "x", "completed_at": "x",
        "executed_sql": "SELECT 1", "prompt_id": "p", "prompt_version": "v14",
        "prompt_hash": "a" * 64, "error_code": None, "error_detail": None,
        "truncated": False, "row_count": 1, "total_row_count": 1,
        "duration_ms": 1,
    }
    assert "## 时间趋势口径" not in export_markdown(run, {"name": "订单"}, result)
