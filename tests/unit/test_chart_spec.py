"""DP-014 unit: ChartSpecBuilder 推导图表规格。

规则：
- 有 date 类型列 + 至少 2 行 + 至少 1 数值列 → 折线图
- 有 text 类型列 + 至少 2 行 + 至少 1 数值列 → 柱状图
- 单行、空结果、无数值列 → None
"""

from __future__ import annotations

import pytest

from datapilot.domain.results.chart_spec import (
    ChartSpec,
    build_chart_spec,
    switch_block_reason,
)
from datapilot.domain.results.result_view import ColumnMeta, ResultView


def _rv(rows, columns=("shop", "amount"), dtypes=("text", "real"), truncated=False, total=None):
    cols = tuple(ColumnMeta(name=n, data_type=t) for n, t in zip(columns, dtypes))
    return ResultView(
        columns=cols,
        rows=tuple(tuple(r) for r in rows),
        row_count=len(rows),
        total_row_count=total if total is not None else len(rows),
        truncated=truncated,
        empty=False,
        result_hash="h" * 64,
        elapsed_ms=0,
    )


class TestChartSpecBuilder:
    # ---- 时间列 → 折线 -------------------------------------------------------

    def test_date_column_prefers_line_chart(self) -> None:
        rv = _rv(
            [("2024-01", 100), ("2024-02", 200), ("2024-03", 150)],
            columns=("month", "amount"),
            dtypes=("date", "real"),
        )
        spec = build_chart_spec(rv)
        assert spec is not None
        assert spec.chart_type == "line"
        assert spec.x_column == "month"
        assert spec.y_columns == ["amount"]
        assert spec.labels == ["2024-01", "2024-02", "2024-03"]
        assert spec.series[0] == [100.0, 200.0, 150.0]

    # ---- 分类列 → 柱状 -------------------------------------------------------

    def test_text_column_prefers_bar_chart(self) -> None:
        rv = _rv(
            [("JD", 1000), ("TM", 2000), ("PDD", 500)],
            columns=("shop", "amount"),
            dtypes=("text", "real"),
        )
        spec = build_chart_spec(rv)
        assert spec is not None
        assert spec.chart_type == "bar"
        assert spec.x_column == "shop"
        assert spec.y_columns == ["amount"]

    # ---- 时间优先于分类 -----------------------------------------------------

    def test_date_takes_priority_over_text(self) -> None:
        rv = _rv(
            [("2024-01", "JD", 100), ("2024-02", "TM", 200)],
            columns=("month", "shop", "amount"),
            dtypes=("date", "text", "real"),
        )
        spec = build_chart_spec(rv)
        assert spec is not None
        assert spec.chart_type == "line"  # 时间优先
        assert spec.x_column == "month"

    # ---- 多数值列 → 多系列 -------------------------------------------------

    def test_multiple_numeric_columns_becomes_multi_series(self) -> None:
        rv = _rv(
            [("JD", 100, 50), ("TM", 200, 80)],
            columns=("shop", "amount", "discount"),
            dtypes=("text", "real", "integer"),
        )
        spec = build_chart_spec(rv)
        assert spec is not None
        assert spec.chart_type == "bar"
        assert set(spec.y_columns) == {"amount", "discount"}
        assert len(spec.series) == 2

    # ---- 单行汇总 → None ---------------------------------------------------

    def test_single_row_returns_none(self) -> None:
        rv = _rv([("Total", 5000)], columns=("label", "amount"), dtypes=("text", "real"))
        assert build_chart_spec(rv) is None

    # ---- 只有数值列无 x 轴 → None -------------------------------------------

    def test_no_category_or_date_column_returns_none(self) -> None:
        rv = _rv(
            [(100.0, 50.0), (200.0, 80.0)],
            columns=("col_a", "col_b"),
            dtypes=("real", "integer"),
        )
        assert build_chart_spec(rv) is None

    # ---- 无数值列 → None ---------------------------------------------------

    def test_no_numeric_column_returns_none(self) -> None:
        rv = _rv(
            [("JD", "Good"), ("TM", "Bad")],
            columns=("shop", "grade"),
            dtypes=("text", "text"),
        )
        assert build_chart_spec(rv) is None

    # ---- 截断标记继承 -------------------------------------------------------

    def test_truncated_flag_inherited(self) -> None:
        rv = _rv(
            [("JD", 1000), ("TM", 2000)],
            columns=("shop", "amount"),
            dtypes=("text", "real"),
            truncated=True,
            total=1234,
        )
        spec = build_chart_spec(rv)
        assert spec is not None
        assert spec.truncated is True
        assert spec.total_rows == 1234
        # result_hash 同源
        assert spec.result_hash == rv.result_hash

    # ---- 空 ResultView 不传入 orchestrator 但 builder 防御 -----------------

    def test_empty_result_view_returns_none(self) -> None:
        rv = ResultView(
            columns=(ColumnMeta(name="shop", data_type="text"),),
            rows=(), row_count=0, total_row_count=0,
            truncated=False, empty=True, result_hash="h" * 64, elapsed_ms=0,
        )
        assert build_chart_spec(rv) is None

    # ---- integer 类型数值列 -------------------------------------------------

    def test_integer_column_accepted_as_numeric(self) -> None:
        rv = _rv(
            [("JD", 100), ("TM", 200)],
            columns=("shop", "count"),
            dtypes=("text", "integer"),
        )
        spec = build_chart_spec(rv)
        assert spec is not None
        assert 100.0 in spec.series[0] or 100 in spec.series[0]


class TestChartTypeOverride:
    """DP-063（FR-042 图表类型切换）：chart_type 覆盖 + 适合性判定。

    规则（docs/20 §3.1，Q1=A / DEC-20261209-61）：
    - build_chart_spec(result, chart_type=...) 人工覆盖自动选型，数据点不变（BR-051）；
    - chart_type=None 行为与现状逐字一致；
    - switch_block_reason：柱状图类别数 > 30 拒绝，折线图始终可画（BR-052）。
    """

    # ---- TC-063-01 覆盖 line：text 轴也画折线，数据同源 ----------------------

    def test_override_line_on_text_axis(self) -> None:
        rv = _rv(
            [("JD", 1000), ("TM", 2000), ("PDD", 500)],
            columns=("shop", "amount"),
            dtypes=("text", "real"),
        )
        auto = build_chart_spec(rv)
        spec = build_chart_spec(rv, chart_type="line")
        assert auto is not None and spec is not None
        assert auto.chart_type == "bar"  # 自动选型仍是柱状
        assert spec.chart_type == "line"
        # BR-051：同一结果集重绘，数值/标签/哈希完全一致
        assert spec.labels == auto.labels
        assert spec.series == auto.series
        assert spec.result_hash == auto.result_hash

    # ---- TC-063-02 覆盖 bar：date 轴也画柱状 --------------------------------

    def test_override_bar_on_date_axis(self) -> None:
        rv = _rv(
            [("2024-01", 100), ("2024-02", 200)],
            columns=("month", "amount"),
            dtypes=("date", "real"),
        )
        spec = build_chart_spec(rv, chart_type="bar")
        assert spec is not None
        assert spec.chart_type == "bar"
        assert spec.x_column == "month"

    # ---- TC-063-03 chart_type=None 自动选型零漂移 ---------------------------

    def test_none_keeps_auto_selection(self) -> None:
        for rows, columns, dtypes, expected in (
            ([("2024-01", 1), ("2024-02", 2)], ("m", "a"), ("date", "real"), "line"),
            ([("JD", 1), ("TM", 2)], ("s", "a"), ("text", "real"), "bar"),
        ):
            rv = _rv(rows, columns=columns, dtypes=dtypes)
            spec = build_chart_spec(rv, chart_type=None)
            assert spec is not None
            assert spec.chart_type == expected

    # ---- TC-063-04 拒绝规则矩阵（Q1=A）：bar>30 类拒绝，边界 30/31 ----------

    def test_bar_blocked_when_categories_exceed_limit(self) -> None:
        rows31 = [(f"c{i}", float(i)) for i in range(31)]
        spec31 = build_chart_spec(_rv(rows31), chart_type="bar")
        assert spec31 is not None
        reason = switch_block_reason(spec31, "bar")
        assert reason is not None
        assert "柱状图" in reason  # 可读原因文案含目标类型

        rows30 = [(f"c{i}", float(i)) for i in range(30)]
        spec30 = build_chart_spec(_rv(rows30), chart_type="bar")
        assert spec30 is not None
        assert switch_block_reason(spec30, "bar") is None  # 边界值可画

    # ---- TC-063-05 折线图始终可画 -------------------------------------------

    def test_line_never_blocked_when_chart_exists(self) -> None:
        rows31 = [(f"c{i}", float(i)) for i in range(31)]
        spec = build_chart_spec(_rv(rows31), chart_type="line")
        assert spec is not None
        assert switch_block_reason(spec, "line") is None
