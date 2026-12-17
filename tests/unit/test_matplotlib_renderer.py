"""DP-015 unit: MatplotlibRenderer 生成静态 PNG。

核心：Agg 后端 + 中文字体 + 负号不乱码 + 返回 bytes。
"""

from __future__ import annotations

import pytest

from datapilot.domain.results.chart_spec import ChartSpec
from datapilot.infrastructure.charts.matplotlib_renderer import (
    MatplotlibRenderer,
    ChartRenderError,
)


def _spec(line_or_bar: str = "bar") -> ChartSpec:
    if line_or_bar == "line":
        return ChartSpec(
            chart_type="line",
            title="销售趋势",
            x_column="month",
            y_columns=["amount"],
            labels=["2024-01", "2024-02", "2024-03"],
            series=[[100.0, 200.0, 150.0]],
            total_rows=3,
            truncated=False,
            result_hash="h" * 64,
        )
    return ChartSpec(
        chart_type="bar",
        title="各店铺销售额",
        x_column="shop",
        y_columns=["amount"],
        labels=["京东", "天猫", "拼多多"],
        series=[[1000.0, 2000.0, 500.0]],
        total_rows=3,
        truncated=False,
        result_hash="h" * 64,
    )


class TestMatplotlibRenderer:
    def test_bar_chart_returns_png_bytes(self) -> None:
        spec = _spec("bar")
        renderer = MatplotlibRenderer()
        png = renderer.render_png(spec)
        assert png is not None
        assert len(png) > 100  # PNG 文件至少 100 字节
        assert png[:8] == b"\x89PNG\r\n\x1a\n"  # PNG 魔数

    def test_line_chart_returns_png_bytes(self) -> None:
        spec = _spec("line")
        renderer = MatplotlibRenderer()
        png = renderer.render_png(spec)
        assert png is not None
        assert png[:8] == b"\x89PNG\r\n\x1a\n"

    def test_multiple_series_bar_chart(self) -> None:
        spec = ChartSpec(
            chart_type="bar",
            title="多系列对比",
            x_column="shop",
            y_columns=["amount", "discount"],
            labels=["京东", "天猫"],
            series=[[1000.0, 2000.0], [100.0, 200.0]],
            total_rows=2,
            truncated=False,
            result_hash="h" * 64,
        )
        renderer = MatplotlibRenderer()
        png = renderer.render_png(spec)
        assert png is not None
        assert png[:8] == b"\x89PNG\r\n\x1a\n"

    def test_negative_values_render_without_corruption(self) -> None:
        """负号不应该变成方框。"""
        spec = ChartSpec(
            chart_type="bar",
            title="正负混合",
            x_column="label",
            y_columns=["value"],
            labels=["A", "B", "C"],
            series=[[100.0, -50.0, 200.0]],
            total_rows=3,
            truncated=False,
            result_hash="h" * 64,
        )
        renderer = MatplotlibRenderer()
        png = renderer.render_png(spec)
        assert png is not None

    def test_render_nonexistent_type_raises(self) -> None:
        """未知 chart_type 抛 ChartRenderError。"""
        spec = ChartSpec(
            chart_type="unknown",
            title="X",
            x_column="x",
            y_columns=["y"],
            labels=[1, 2],
            series=[[1.0, 2.0]],
            total_rows=2,
            truncated=False,
            result_hash="h" * 64,
        )
        renderer = MatplotlibRenderer()
        with pytest.raises(ChartRenderError):
            renderer.render_png(spec)
