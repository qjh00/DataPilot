"""DP-015：Matplotlib Agg 后端渲染静态 PNG。

关键设计：
- 在 import pyplot 之前设置 matplotlib.use("Agg")（必须）
- 强制关闭 plt.rcParams['axes.unicode_minus'] = False 防负号变方框
- 中文字体按优先级尝试（Windows 默认有 YaHei / SimHei / SimSun）
- 渲染完必须 plt.close(fig) 释放句柄，防止内存泄漏
"""

from __future__ import annotations

import io
import logging
from pathlib import Path
from typing import Iterable

from datapilot.domain.results.chart_spec import ChartSpec

_LOGGER = logging.getLogger("datapilot.chart")


class ChartRenderError(Exception):
    """图表渲染失败。由 ChartService 捕获并降级为 CHART_RENDER_FAILED 事件。"""


# 延迟 import：matplotlib 只在渲染时加载，避免 import 链变慢
def _import_matplotlib():
    import matplotlib
    # 必须在 import pyplot 之前设好后端
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    # 防负号变方框
    plt.rcParams["axes.unicode_minus"] = False
    return matplotlib, plt


# Windows 常见中文字体尝试顺序
_CHINESE_FONT_CANDIDATES: tuple[str, ...] = (
    "Microsoft YaHei",
    "SimHei",
    "SimSun",
    "DejaVu Sans",  # 最后兜底（非中文）
)


def _try_chinese_font(plt) -> str | None:
    """尝试找到可用的中文字体，设置 rcParams。返回使用的字体名。"""
    try:
        from matplotlib import font_manager
        available = {f.name for f in font_manager.fontManager.ttflist}
    except Exception:  # noqa: BLE001
        return None

    for candidate in _CHINESE_FONT_CANDIDATES:
        if candidate in available:
            plt.rcParams["font.sans-serif"] = [candidate]
            return candidate
    return None


class MatplotlibRenderer:
    DPI = 150
    FIG_SIZE = (10, 6)

    def render_png(self, spec: ChartSpec) -> bytes:
        """渲染 ChartSpec 为 PNG bytes。"""
        matplotlib, plt = _import_matplotlib()
        font = _try_chinese_font(plt)
        if font is None:
            _LOGGER.warning("no_chinese_font_found", extra={"event": "no_chinese_font"})

        fig, ax = plt.subplots(figsize=self.FIG_SIZE, dpi=self.DPI)

        try:
            self._draw(ax, spec)
        except Exception as exc:  # noqa: BLE001
            plt.close(fig)
            raise ChartRenderError(f"绘制失败: {type(exc).__name__}: {exc}") from exc

        # 标题 + 截断提示
        title = spec.title
        if spec.truncated:
            title += "（已截断，仅展示前 500 行）"
        ax.set_title(title, fontsize=14)
        ax.set_xlabel(spec.x_column)
        ax.legend(spec.y_columns)

        fig.tight_layout()

        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=self.DPI)
        buf.seek(0)
        png = buf.read()
        plt.close(fig)
        return png

    def _draw(self, ax, spec: ChartSpec) -> None:
        if spec.chart_type == "line":
            self._draw_line(ax, spec)
        elif spec.chart_type == "bar":
            self._draw_bar(ax, spec)
        else:
            raise ChartRenderError(f"未知 chart_type: {spec.chart_type!r}")

    def _draw_line(self, ax, spec: ChartSpec) -> None:
        x = list(range(len(spec.labels)))
        for i, (col_name, series) in enumerate(zip(spec.y_columns, spec.series)):
            ax.plot(x, series, marker="o", label=col_name, linewidth=2)
        ax.set_xticks(x)
        ax.set_xticklabels([str(l) for l in spec.labels], rotation=30, ha="right")

    def _draw_bar(self, ax, spec: ChartSpec) -> None:
        n_series = len(spec.y_columns)
        x = list(range(len(spec.labels)))
        bar_width = 0.8 / max(n_series, 1)
        for i, (col_name, series) in enumerate(zip(spec.y_columns, spec.series)):
            offset = (i - (n_series - 1) / 2) * bar_width
            ax.bar([xi + offset for xi in x], series, width=bar_width, label=col_name)
        ax.set_xticks(x)
        ax.set_xticklabels([str(l) for l in spec.labels], rotation=30, ha="right")
