"""DP-015：图表服务主入口。

职责：build_spec → render → 存磁盘 PNG + artifact 记录 → 写事件。
任何失败都降级（CHART_RENDER_FAILED 事件），不影响 RunState。
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from datapilot.domain.results.chart_spec import (
    ChartSpec,
    ChartType,
    build_chart_spec,
)
from datapilot.domain.results.result_view import ResultView
from datapilot.infrastructure.charts.matplotlib_renderer import (
    ChartRenderError,
    MatplotlibRenderer,
)

_LOGGER = logging.getLogger("datapilot.chart")


class ChartService:
    def __init__(
        self,
        *,
        renderer: MatplotlibRenderer | None = None,
        workspace_root: Path,
    ) -> None:
        self._renderer = renderer or MatplotlibRenderer()
        self._exports_dir = workspace_root / "exports"

    def generate_chart(
        self,
        *,
        run_id: str,
        result_view: ResultView,
        chart_type: ChartType | None = None,
    ) -> tuple[str | None, str | None]:
        """尝试生成图表。

        Args:
            chart_type: FR-042 图表类型切换——人工指定图表类型；None = 自动选型
                （与 DP-015 行为一致）。

        Returns:
            (artifact_kind, None)       —— 成功，返回 artifact kind（"chart_png"）
            (None, reason_string)      —— 降级，返回原因（"skipped" / "render_failed" / "storage_failed"）
        """
        spec = build_chart_spec(result_view, chart_type=chart_type)
        if spec is None:
            return None, "skipped"
        auto_spec = build_chart_spec(result_view)

        # 渲染
        try:
            png = self._renderer.render_png(spec)
        except ChartRenderError as exc:
            _LOGGER.warning(
                "chart_render_failed",
                extra={
                    "event": "chart_render_failed",
                    "run_id": run_id,
                    "error": str(exc),
                },
            )
            return None, "render_failed"
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning(
                "chart_render_unexpected",
                extra={
                    "event": "chart_render_failed",
                    "run_id": run_id,
                    "error_type": type(exc).__name__,
                },
            )
            return None, "render_failed"

        # 存磁盘 + 返回 artifact 元数据（由 orchestrator 写数据库）
        try:
            png_hash = hashlib.sha256(png).hexdigest()
            artifact_rel_path = f"exports/{run_id}/chart.png"
            self._exports_dir.mkdir(parents=True, exist_ok=True)
            png_path = self._exports_dir / f"{run_id}" / "chart.png"
            png_path.parent.mkdir(parents=True, exist_ok=True)
            png_path.write_bytes(png)

            metadata = {
                "chart_type": spec.chart_type,
                "title": spec.title,
                "x_column": spec.x_column,
                "y_columns": spec.y_columns,
                "png_sha256": png_hash,
                "source_result_hash": spec.result_hash,
                # DP-064（FR-042）：附加键，向后兼容
                "is_default": (
                    auto_spec is not None and spec.chart_type == auto_spec.chart_type
                ),
                "switched_at": (
                    datetime.now(timezone.utc).isoformat()
                    if chart_type is not None
                    else None
                ),
            }
            return "chart_png", json.dumps(metadata, ensure_ascii=False)
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning(
                "chart_storage_failed",
                extra={
                    "event": "chart_render_failed",
                    "run_id": run_id,
                    "error_type": type(exc).__name__,
                },
            )
            return None, "storage_failed"
