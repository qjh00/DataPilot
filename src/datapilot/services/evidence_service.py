"""DP-008：证据完整性校验与证据视图构建。

规则：只有 SUCCEEDED / EMPTY 状态要求证据完整；任一关键字段缺失即抛
EvidenceIncomplete，由编排层捕获后将 run 标记为 FAILED，确保"证据不完整
不能成功"。
"""

from __future__ import annotations

import json
from typing import Any

from datapilot.domain.runs.run_state import RunState


class EvidenceIncomplete(Exception):
    """证据缺失，运行不得标记成功。"""


# 成功/空结果必须具备的证据字段
_REQUIRED_FIELDS: tuple[str, ...] = (
    "executed_sql",
    "prompt_id",
    "prompt_version",
    "prompt_hash",
    "result_hash",
    "semantic_snapshot_json",
)

_SUCCESS_STATES = frozenset({RunState.SUCCEEDED, RunState.EMPTY})


class EvidenceService:
    @staticmethod
    def check_complete(state: RunState, **fields: Any) -> None:
        """校验成功类状态的证据完整性，缺失则抛 EvidenceIncomplete。"""
        if state not in _SUCCESS_STATES:
            return
        for name in _REQUIRED_FIELDS:
            value = fields.get(name)
            if value is None or (isinstance(value, str) and value.strip() == ""):
                raise EvidenceIncomplete(f"证据缺失: {name}")

    @staticmethod
    def build_query_scope(
        run: dict[str, Any],
        fields: list[Any] | None = None,
    ) -> dict[str, Any]:
        """从已保存意图生成不含内部标识的只读查询条件投影。

        旧记录或拒绝运行没有 intent 时返回 None/空集合，由前端明确显示未登记，
        不从用户问题反推条件。过滤值是查询数据的一部分，按已保存值原样展示。
        """
        raw = run.get("intent_json")
        if not raw:
            return {"time_range": None, "filters": [], "available": False}
        try:
            intent = json.loads(raw) if isinstance(raw, str) else raw
        except (json.JSONDecodeError, TypeError, AttributeError):
            return {"time_range": None, "filters": [], "available": False}
        if not isinstance(intent, dict):
            return {"time_range": None, "filters": [], "available": False}

        labels = {
            getattr(field, "id", None): getattr(field, "source_name", None)
            for field in (fields or [])
        }

        def safe_field(field_id: Any) -> dict[str, Any]:
            fid = field_id if isinstance(field_id, str) else None
            return {
                "field_label": labels.get(fid) or "查询字段",
            }

        time_range = intent.get("time_range")
        safe_time: dict[str, Any] | None = None
        if isinstance(time_range, dict):
            safe_time = {
                "kind": time_range.get("kind"),
                "start": time_range.get("start"),
                "end": time_range.get("end"),
                "value": time_range.get("value"),
                "unit": time_range.get("unit"),
                "grain": time_range.get("grain") or time_range.get("trend_grain"),
                "field": safe_field(time_range.get("field_id")),
            }
        filters: list[dict[str, Any]] = []
        raw_filters = intent.get("filters") or []
        if isinstance(raw_filters, list):
            for item in raw_filters[:100]:
                if not isinstance(item, dict):
                    continue
                filters.append({
                    "field": safe_field(item.get("field_id")),
                    "op": item.get("op"),
                    "value": item.get("value", item.get("values")),
                })
        return {
            "time_range": safe_time,
            "filters": filters,
            "available": True,
        }

    @staticmethod
    def build_view(run: dict[str, Any]) -> dict[str, Any]:
        """构建 GET /runs/{id}/evidence 的输出结构。

        返回平铺字段（匹配前端 EvidenceView 接口），不返回嵌套对象。
        """
        state = RunState(run["state"])
        has_sql = state in _SUCCESS_STATES
        return {
            "run_id": run["id"],
            "dataset_id": run["dataset_id"],
            "data_version": run["data_version"],
            "state": run["state"],
            "executed_sql": run["executed_sql"] if has_sql else None,
            "prompt_id": run["prompt_id"] if has_sql else None,
            "prompt_version": run["prompt_version"] if has_sql else None,
            "prompt_hash": run["prompt_hash"] if has_sql else None,
            "executed_at": run["started_at"] or run["completed_at"],
            "duration_ms": run["duration_ms"],
            "row_count": run["row_count"],
            "total_row_count": run["total_row_count"],
            "truncated": bool(run["truncated"]) if run["truncated"] is not None else None,
            # DP-073（Q4=A / BR-061）：run 建立时固化的指标版本（历史 run 显示旧版本号）
            "metric_versions": _metric_versions(run),
        }


def _metric_versions(run: dict[str, Any]) -> list[dict[str, Any]] | None:
    """从语义快照解析指标版本清单；无指标/快照缺失/解析失败时返回 None。"""
    raw = run.get("semantic_snapshot_json")
    if not raw:
        return None
    try:
        metrics = json.loads(raw).get("metrics") or []
    except Exception:
        return None
    if not metrics:
        return None
    return [
        {
            "metric_id": m.get("metric_id"),
            "name": m.get("name"),
            "revision": m.get("revision"),
        }
        for m in metrics
    ]
