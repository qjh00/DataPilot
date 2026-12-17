"""DP-014 单元测试：ResultSummaryService 构造受限结果摘要。

摘要规则：只暴露数值集合 + 最多 3 行样例，不发全量 rows。
"""

from __future__ import annotations

import pytest

from datapilot.domain.results.result_view import ColumnMeta, ResultView
from datapilot.services.result_summary_service import build_result_summary


def _rv(rows, columns=("shop", "amount"), dtypes=("text", "real")) -> ResultView:
    cols = tuple(ColumnMeta(name=n, data_type=t) for n, t in zip(columns, dtypes))
    return ResultView(
        columns=cols,
        rows=tuple(tuple(r) for r in rows),
        row_count=len(rows),
        total_row_count=len(rows),
        truncated=False,
        empty=False,
        result_hash="h" * 64,
        elapsed_ms=100,
    )


class TestResultSummaryService:
    def test_numeric_values_extracted(self) -> None:
        rv = _rv([("JD", 1234.56), ("TM", 5000.0), ("JD", 999.0)])
        summary = build_result_summary(rv)
        # 数值列(amount=real)的所有值都提取
        assert 1234.56 in summary.numeric_values
        assert 5000.0 in summary.numeric_values
        assert 999.0 in summary.numeric_values

    def test_text_columns_excluded_from_numeric(self) -> None:
        """文本列(shop)不进 numeric_values。"""
        rv = _rv([("JD", 100.0), ("TM", 200.0)])
        summary = build_result_summary(rv)
        assert "JD" not in summary.numeric_values
        assert 100.0 in summary.numeric_values

    def test_sample_rows_limited_to_3(self) -> None:
        rows = [("JD", float(i)) for i in range(10)]
        rv = _rv(rows)
        summary = build_result_summary(rv)
        assert len(summary.sample_rows) == 3
        # 样例是前 3 行
        assert summary.sample_rows[0]["amount"] == 0.0
        assert summary.sample_rows[2]["amount"] == 2.0

    def test_empty_result_empty_numeric_values(self) -> None:
        cols = (ColumnMeta(name="shop", data_type="text"),)
        rv = ResultView(
            columns=cols, rows=(), row_count=0, total_row_count=0,
            truncated=False, empty=True, result_hash="h" * 64, elapsed_ms=0,
        )
        summary = build_result_summary(rv)
        assert summary.numeric_values == []
        assert summary.sample_rows == []
        assert summary.row_count == 0
        assert summary.is_empty is True

    def test_int_and_float_both_extracted(self) -> None:
        rv = _rv(
            [("JD", 100), ("TM", 200.5)],
            columns=("shop", "amount"),
            dtypes=("text", "integer"),
        )
        # integer 也进 numeric_values
        summary = build_result_summary(rv)
        assert 100 in summary.numeric_values or 100.0 in summary.numeric_values
        assert 200.5 in summary.numeric_values

    def test_truncated_flag_carried(self) -> None:
        rv = ResultView(
            columns=(ColumnMeta(name="a", data_type="real"),),
            rows=((1.0,), (2.0,)), row_count=2, total_row_count=1234,
            truncated=True, empty=False, result_hash="h" * 64, elapsed_ms=0,
        )
        summary = build_result_summary(rv)
        assert summary.truncated is True
        assert summary.total_row_count == 1234


def _context(rows, columns=("shop", "amount"), dtypes=("text", "real"), **kwargs):
    return build_result_summary(_rv(rows, columns, dtypes, **kwargs)).to_prompt_context()


class TestUI10Task7CoverageAndFacts:
    def test_small_grouped_result_provides_every_row_fact_and_derived_values(self) -> None:
        context = _context([("JD", 100), ("TM", 200), ("PDD", 300)])

        assert context["coverage"] == {
            "mode": "all_rows",
            "total_rows": 3,
            "provided_rows": 3,
        }
        assert context["primary_dimension"] == "shop"
        assert context["primary_numeric_column"] == "amount"
        assert context["dimension_facts"] == [
            {"label": "JD", "value": 100.0},
            {"label": "TM", "value": 200.0},
            {"label": "PDD", "value": 300.0},
        ]
        assert context["key_facts"]["row_count"] == 3
        assert context["key_facts"]["sum"] == pytest.approx(600.0)
        assert context["key_facts"]["max"] == {"label": "PDD", "value": 300.0}
        assert context["key_facts"]["min"] == {"label": "JD", "value": 100.0}
        # 原始值、行数、覆盖值和派生合计都进入同一个数字白名单。
        for number in (100.0, 200.0, 300.0, 600.0, 3.0):
            assert number in context["numeric_values"]
        assert "全部 3 行" in context["coverage_notice"]

    def test_twenty_rows_is_inclusive_and_keeps_all_labels(self) -> None:
        rows = [(f"C{i:02d}", i + 1) for i in range(20)]
        context = _context(rows)

        assert context["coverage"]["mode"] == "all_rows"
        assert context["coverage"]["provided_rows"] == 20
        assert len(context["dimension_facts"]) == 20
        assert context["dimension_facts"][-1] == {"label": "C19", "value": 20.0}
        assert context["key_facts"]["sum"] == pytest.approx(210.0)

    def test_twenty_one_rows_only_provides_three_samples_and_no_omitted_labels(self) -> None:
        rows = [(f"C{i:02d}", i + 1) for i in range(21)]
        context = _context(rows)
        serialized = repr(context)

        assert context["coverage"] == {
            "mode": "sample_rows",
            "total_rows": 21,
            "provided_rows": 3,
            "omitted_rows": 18,
        }
        assert len(context["sample_rows"]) == 3
        assert [item["label"] for item in context["dimension_facts"]] == [
            "C00",
            "C01",
            "C02",
        ]
        assert "C03" not in serialized
        assert "C20" not in serialized
        assert context["key_facts"]["sum"] is None
        assert "仅依据前 3 行样例，其余行未逐行解读" in context["coverage_notice"]
        assert "不可推断" in context["coverage_notice"]

    def test_empty_result_has_zero_coverage_and_no_derived_zero(self) -> None:
        rv = ResultView(
            columns=(ColumnMeta(name="shop", data_type="text"),),
            rows=(), row_count=0, total_row_count=0,
            truncated=False, empty=True, result_hash="h" * 64, elapsed_ms=0,
        )
        context = build_result_summary(rv).to_prompt_context()

        assert context["coverage"] == {
            "mode": "sample_rows",
            "total_rows": 0,
            "provided_rows": 0,
            "omitted_rows": 0,
        }
        assert context["dimension_facts"] == []
        assert context["key_facts"]["sum"] is None
        assert context["numeric_values"] == []

    def test_total_row_count_is_program_fact_and_allowed_overall_number(self) -> None:
        result = ResultView(
            columns=(
                ColumnMeta(name="shop", data_type="text"),
                ColumnMeta(name="amount", data_type="real"),
            ),
            rows=(("JD", 100), ("TM", 200), ("PDD", 300)),
            row_count=3,
            total_row_count=1634,
            truncated=True,
            empty=False,
            result_hash="h" * 64,
            elapsed_ms=0,
        )
        context = build_result_summary(result).to_prompt_context()
        assert context["key_facts"]["total_row_count"] == 1634
        assert 1634.0 in context["numeric_values"]

        from datapilot.infrastructure.model.explanation_validator import (
            validate_explanation_grounded,
        )
        assert validate_explanation_grounded(
            summary=context,
            observations=["当前返回 3 行，符合条件共 1634 行。"],
        ) is True

    def test_truncated_result_never_gets_full_result_facts(self) -> None:
        result = ResultView(
            columns=(
                ColumnMeta(name="shop", data_type="text"),
                ColumnMeta(name="amount", data_type="real"),
            ),
            rows=(("JD", 100), ("TM", 200), ("PDD", 300)),
            row_count=3,
            total_row_count=99,
            truncated=True,
            empty=False,
            result_hash="h" * 64,
            elapsed_ms=0,
        )
        context = build_result_summary(result).to_prompt_context()

        assert context["coverage"]["mode"] == "sample_rows"
        assert len(context["sample_rows"]) == 3
        assert context["key_facts"]["sum"] is None
        assert context["key_facts"]["max"] is None

    def test_total_count_mismatch_cannot_claim_all_rows(self) -> None:
        result = ResultView(
            columns=(
                ColumnMeta(name="shop", data_type="text"),
                ColumnMeta(name="amount", data_type="real"),
            ),
            rows=(("JD", 100), ("TM", 200)),
            row_count=2,
            total_row_count=21,
            truncated=False,
            empty=False,
            result_hash="h" * 64,
            elapsed_ms=0,
        )
        context = build_result_summary(result).to_prompt_context()
        assert context["coverage"]["mode"] == "sample_rows"
        assert context["coverage"]["total_rows"] == 2
        assert context["key_facts"]["sum"] is None

    def test_multiple_numeric_columns_are_ambiguous_and_fall_back(self) -> None:
        context = _context(
            [("JD", 100, 10), ("TM", 200, 20)],
            columns=("shop", "amount", "profit"),
            dtypes=("text", "real", "integer"),
        )

        assert context["coverage"]["mode"] == "sample_rows"
        assert context["primary_dimension"] == "shop"
        assert context["primary_numeric_column"] is None
        assert context["dimension_facts"] == []
        assert context["key_facts"]["sum"] is None

    def test_multiple_text_dimensions_are_ambiguous_and_fall_back(self) -> None:
        context = _context(
            [("JD", "华东", 100), ("TM", "华南", 200)],
            columns=("shop", "region", "amount"),
            dtypes=("text", "text", "real"),
        )

        assert context["coverage"]["mode"] == "sample_rows"
        assert context["primary_dimension"] is None
        assert context["primary_numeric_column"] == "amount"
        assert context["dimension_facts"] == []

    def test_no_text_dimension_falls_back(self) -> None:
        context = _context(
            [(100,), (200,)], columns=("amount",), dtypes=("real",)
        )

        assert context["coverage"]["mode"] == "sample_rows"
        assert context["primary_dimension"] is None
        assert context["dimension_facts"] == []

    def test_single_date_period_dimension_gets_grounded_facts(self) -> None:
        context = _context(
            [("2026-07", 100), ("2026-08", 200), ("2026-09", 300)],
            columns=("交易日期·按月汇总", "商品净销售额(元)合计"),
            dtypes=("date", "real"),
        )

        assert context["mapping_status"] == "unique"
        assert context["primary_dimension"] == "交易日期·按月汇总"
        assert context["dimension_facts"] == [
            {"label": "2026-07", "value": 100.0},
            {"label": "2026-08", "value": 200.0},
            {"label": "2026-09", "value": 300.0},
        ]
        assert context["key_facts"]["sum"] == pytest.approx(600.0)

    @pytest.mark.parametrize("invalid", [None, float("nan"), float("inf"), "N/A"])
    def test_invalid_primary_values_do_not_generate_uncertain_aggregates(
        self, invalid
    ) -> None:
        context = _context([("JD", 100), ("UNKNOWN", invalid)])
        import json

        assert context["coverage"]["mode"] == "all_rows"
        assert context["dimension_facts"][1] == {"label": "UNKNOWN", "value": None}
        assert context["key_facts"]["sum"] is None
        assert context["key_facts"]["max"] is None
        assert context["key_facts"]["min"] is None
        assert all(
            isinstance(value, (int, float))
            and value == value
            and abs(value) != float("inf")
            for value in context["numeric_values"]
        )
        # 上下文必须可被严格 JSON 序列化，不能发送 NaN/Infinity。
        json.dumps(context, ensure_ascii=False, allow_nan=False)

    def test_duplicate_dimension_label_suppresses_uncertain_min_label(self) -> None:
        context = _context([("JD", 100), ("JD", 200), ("TM", 300)])

        assert context["key_facts"]["sum"] == pytest.approx(600.0)
        assert context["key_facts"]["min"] is None
        assert context["key_facts"]["max"] == {"label": "TM", "value": 300.0}

    def test_tied_extrema_suppress_max_and_min(self) -> None:
        context = _context([("JD", 300), ("TM", 300), ("PDD", 100), ("TT", 100)])

        assert context["key_facts"]["max"] is None
        assert context["key_facts"]["min"] is None
        assert context["key_facts"]["sum"] == pytest.approx(800.0)

    def test_sort_direction_requires_explicit_order_metadata_not_row_monotonicity(
        self,
    ) -> None:
        # ResultView 不携带 ORDER BY 元数据；数据库返回的当前行序不能证明
        # 结果已按该数值列排序，即使数值恰好单调也不得生成 asc/desc。
        desc = _context([("A", 300), ("B", 200), ("C", 100)])
        asc = _context([("A", 100), ("B", 200), ("C", 300)])
        mixed = _context([("A", 100), ("B", 300), ("C", 200)])
        equal = _context([("A", 100), ("B", 100)])

        assert desc["key_facts"]["sort_direction"] is None
        assert asc["key_facts"]["sort_direction"] is None
        assert mixed["key_facts"]["sort_direction"] is None
        assert equal["key_facts"]["sort_direction"] is None

    def test_prompt_context_exposes_no_internal_ids_hash_or_sql(self) -> None:
        result = ResultView(
            columns=(
                ColumnMeta(
                    name="shop", data_type="text", source_field_id="f_secret_shop"
                ),
                ColumnMeta(
                    name="amount", data_type="real", source_field_id="f_secret_amount"
                ),
            ),
            rows=(("JD", 100),),
            row_count=1,
            total_row_count=1,
            truncated=False,
            empty=False,
            result_hash="h" * 64,
            elapsed_ms=12,
        )
        context = build_result_summary(result).to_prompt_context()
        serialized = repr(context)

        assert "f_secret" not in serialized
        assert "result_hash" not in context
        assert "elapsed_ms" not in context
        assert "sql" not in serialized.lower()
        assert result.result_hash == "h" * 64
