"""DP-015：ChartSpec 领域模型。

ChartSpec 只消费 ResultView（不重新查询、不二次聚合），决定：
- 图表类型（line / bar）
- x 轴列（第一个 date 或第一个 text 列）
- y 轴列（所有 numeric 类型列）
- 同源标记（result_hash 与 ResultView 相同）
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from datapilot.domain.results.result_view import ColumnMeta, ResultView

ChartType = Literal["line", "bar"]

# 数值类型（从 ColumnMeta.data_type 判断）
_NUMERIC_TYPES = frozenset({"real", "integer"})

# DP-063（FR-042，DEC-20261209-61）：柱状图类别数上限。
# 超过该值柱子过密不可读，拒绝绘制柱状图（BR-052），建议改用折线图。
_BAR_MAX_CATEGORIES = 30


@dataclass(frozen=True, slots=True)
class ChartSpec:
    chart_type: ChartType
    title: str
    x_column: str
    y_columns: list[str]
    labels: list  # x 轴标签值（来自 rows 里的 x_column 列）
    series: list[list[float]]  # 每个 y_column 一组数值
    total_rows: int
    truncated: bool
    result_hash: str


def build_chart_spec(
    result: ResultView, chart_type: ChartType | None = None
) -> ChartSpec | None:
    """从 ResultView 推导图表规格。

    Args:
        result: 查询结果视图。
        chart_type: 人工覆盖的图表类型（FR-042 图表类型切换）；
            None = 保持自动选型（date 列 → line，否则 bar），行为与 DP-015 一致。

    Returns:
        ChartSpec  —— 有足够数据可以出图
        None       —— 单行 / 空结果 / 无数值列 / 无 x 轴列
    """
    if result.empty or result.row_count <= 1:
        return None

    cols: tuple[ColumnMeta, ...] = result.columns

    # 趋势周期优先于普通分类；月/季度虽为 text，也必须默认折线。
    period_col = next((c for c in cols if c.semantic == "time_period"), None)
    date_col = next((c for c in cols if c.data_type == "date"), None)
    text_col = next((c for c in cols if c.data_type == "text"), None)
    x_col = period_col or date_col or text_col
    if x_col is None:
        return None  # 没找到 x 轴

    # 数值列（real / integer）
    numeric_cols = [c for c in cols if c.data_type in _NUMERIC_TYPES]
    if not numeric_cols:
        return None  # 无数值列

    # 列索引映射
    col_index = {c.name: i for i, c in enumerate(cols)}
    x_idx = col_index[x_col.name]

    # 提取 labels
    labels = [row[x_idx] for row in result.rows]

    # 提取每个数值列的 series
    series: list[list[float]] = []
    for nc in numeric_cols:
        idx = col_index[nc.name]
        values: list[float] = []
        for row in result.rows:
            raw = row[idx]
            if raw is None:
                values.append(0.0)
                continue
            try:
                values.append(float(raw))
            except (TypeError, ValueError):
                values.append(0.0)
        series.append(values)

    resolved_type: ChartType = (
        chart_type
        if chart_type is not None
        else ("line" if period_col is not None or date_col is not None else "bar")
    )

    return ChartSpec(
        chart_type=resolved_type,
        title=_default_title(
            x_col.name,
            [c.name for c in numeric_cols],
            resolved_type,
            grain=(
                x_col.time_grain
                if x_col.semantic == "time_period"
                and x_col.time_grain in {"week", "month", "quarter"}
                else None
            ),
        ),
        x_column=x_col.name,
        y_columns=[c.name for c in numeric_cols],
        labels=labels,
        series=series,
        total_rows=result.total_row_count,
        truncated=result.truncated,
        result_hash=result.result_hash,
    )


def switch_block_reason(spec: ChartSpec, chart_type: ChartType) -> str | None:
    """判定所选图表类型是否适合当前数据（FR-042 验收 2，BR-052）。

    规则（Q1=A / DEC-20261209-61）：
    - 柱状图：x 轴类别数（数据点组数）> _BAR_MAX_CATEGORIES 时拒绝，返回可读原因；
    - 折线图：能出图即至少 2 个数据点，始终可画。

    Returns:
        None —— 可以绘制；str —— 拒绝原因（面向用户的可读文案）。
    """
    if chart_type == "bar" and len(spec.labels) > _BAR_MAX_CATEGORIES:
        return (
            f"数据类别过多（{len(spec.labels)} 类，上限 {_BAR_MAX_CATEGORIES} 类），"
            "柱状图不可读，建议折线图"
        )
    return None


def _default_title(
    x_col: str, y_cols: list[str], chart_type: ChartType, *, grain: str | None = None
) -> str:
    prefix = "趋势图" if chart_type == "line" else "分布图"
    grain_label = {
        "week": "自然周（周一日期）",
        "month": "自然月",
        "quarter": "自然季度",
    }.get(grain or "", "")
    grain_suffix = f" · {grain_label}" if grain_label else ""
    y = "、".join(y_cols)
    return f"{y} 按 {x_col}{grain_suffix} {prefix}"
