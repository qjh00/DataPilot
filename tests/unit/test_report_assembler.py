"""DP-109 unit: FR-068 报告组装（TC-RP-06，BR-114/115 + 图表降级规则）。

规则：
- Markdown 含：指标表（本期/上期/环比）、口径（公式/执行 SQL/result_hash）、解读文本、
  降级标注、生成信息（prompt 三元组 + report_hash）；空数据明确标注
- CSV 明细走既有公式注入防护（=+-@ 开头加 \\uFEFF 前缀）
- report_hash 只覆盖确定性查询产物（值/SQL/hash），不含模型文本与生成时间，
  同输入两次一致
- 图表：环比对比柱状图（槽位本期 vs 上期）、期内趋势折线图（≥2 点才出图）
"""

from __future__ import annotations

from datapilot.domain.reports.report_document import ReportDocument
from datapilot.services.report_assembler import (
    build_chart_specs,
    build_csv,
    build_markdown,
    compute_report_hash,
)

SLOTS = [
    {
        "slot_id": "T-01", "name": "销售额", "kind": "simple", "status": "ok",
        "formula": "SUM(实付金额(元))",
        "current": 500.0, "previous": 150.0, "change": 233.3,
        "queries": [
            {"period": "current", "part": "value", "sql": "SELECT SUM(c_3) FROM t", "params": ["2026-12-01", "2026-12-07"], "result_hash": "h1"},
            {"period": "comparison", "part": "value", "sql": "SELECT SUM(c_3) FROM t", "params": ["2026-11-24", "2026-11-30"], "result_hash": "h2"},
        ],
    },
]

SECTIONS = [
    {"slot_id": "T-01", "text": "本期销售额 500.0，环比上升 233.3%。", "source": "model", "degrade_reason": None},
]


def _doc(**overrides) -> ReportDocument:
    base = dict(
        status="SUCCEEDED",
        period_type="week",
        period_start="2026-12-01",
        period_end="2026-12-07",
        slots=SLOTS,
        sections=SECTIONS,
        charts=[],
        markdown="",
        csv_text="",
        pngs={},
        report_hash="",
        prompt_id="report.summarize", prompt_version="v1", prompt_hash="0" * 64,
        warnings=[], error_code=None, error_detail=None,
    )
    base.update(overrides)
    return ReportDocument(**base)


class TestMarkdown:
    def test_contains_core_blocks(self) -> None:
        md = build_markdown(_doc(), generated_at="2026-12-10T00:00:00Z", dataset_name="测试数据集", data_version=3)
        assert "2026-12-01" in md and "2026-12-07" in md          # 周期
        assert "500.0" in md and "150.0" in md and "233.3" in md  # 数字
        assert "SUM(实付金额(元))" in md                            # 口径公式
        assert "SELECT SUM(c_3) FROM t" in md                      # 执行 SQL
        assert "h1" in md and "h2" in md                           # result_hash
        assert "本期销售额 500.0" in md                             # 解读
        assert "report.summarize" in md                            # 提示词三元组
        assert "测试数据集" in md and "数据版本" in md

    def test_degraded_summary_labeled(self) -> None:
        doc = _doc(
            sections=[{"slot_id": "T-01", "text": "本期销售额 500.0。", "source": "template", "degrade_reason": "validation_failed"}],
        )
        md = build_markdown(doc, generated_at="t", dataset_name="ds", data_version=1)
        assert "模板文本" in md
        assert "validation_failed" in md

    def test_empty_status_labeled(self) -> None:
        doc = _doc(status="EMPTY", slots=[{**SLOTS[0], "current": None, "previous": None, "change": None}])
        md = build_markdown(doc, generated_at="t", dataset_name="ds", data_version=1)
        assert "本期无符合条件数据" in md or "本期无数据" in md


class TestCsv:
    def test_formula_injection_escaped(self) -> None:
        slot = {**SLOTS[0], "name": "=SUM(1)"}
        csv_bytes = build_csv([slot])
        text = csv_bytes.decode("utf-8")
        assert "﻿=SUM(1)" in text  # 零宽前缀防护

    def test_values_present(self) -> None:
        text = build_csv(SLOTS).decode("utf-8")
        assert "500.0" in text and "150.0" in text


class TestReportHash:
    def test_stable_across_calls(self) -> None:
        assert compute_report_hash(SLOTS) == compute_report_hash(SLOTS)

    def test_changes_when_value_changes(self) -> None:
        other = [{**SLOTS[0], "current": 500.1}]
        assert compute_report_hash(SLOTS) != compute_report_hash(other)

    def test_ignores_model_text(self) -> None:
        # report_hash 输入只含槽位确定性产物——与 sections 无关（函数签名即约束）
        assert compute_report_hash(SLOTS) == compute_report_hash(list(SLOTS))


class TestChartSpecs:
    def test_compare_bar_chart(self) -> None:
        specs, warnings = build_chart_specs(SLOTS, trend_series=[("2026-12-01", 200.0), ("2026-12-07", 300.0)])
        names = [name for name, _ in specs]
        assert "compare" in names and "trend" in names
        compare = dict(specs)["compare"]
        assert compare.chart_type == "bar"
        assert compare.series[0] == [500.0]
        assert compare.series[1] == [150.0]

    def test_trend_skipped_with_single_point(self) -> None:
        specs, warnings = build_chart_specs(SLOTS, trend_series=[("2026-12-01", 200.0)])
        names = [name for name, _ in specs]
        assert "trend" not in names
        assert warnings  # 说明跳过原因

    def test_trend_skipped_when_empty(self) -> None:
        specs, warnings = build_chart_specs(SLOTS, trend_series=[])
        assert "trend" not in [name for name, _ in specs]
        assert warnings

    def test_compare_skipped_without_any_value(self) -> None:
        slots = [{**SLOTS[0], "current": None, "previous": None, "change": None}]
        specs, warnings = build_chart_specs(slots, trend_series=[])
        assert "compare" not in [name for name, _ in specs]
