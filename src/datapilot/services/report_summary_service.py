"""DP-108：FR-068 受限报告解读服务（BR-115/116）。

职责编排（与 ExplanationService 同构）：
1. 构造受限数值摘要（槽位指标名/本期/上期/环比 + 数值集合，不含明细行）
2. 调 gateway.summarize_report() → 模型解读 JSON
3. 解析 ReportSummary + 结构校验（恰好覆盖请求槽位，禁创造新指标）
4. 数字双校验（explanation_validator，±0.01 容差）
5. 任何失败 → 返回降级原因字符串，绝不抛异常（降级不改变报告成功状态）

提示词：report.summarize v1（PromptRegistry 加载 + SHA-256 校验，BR-121）。
"""

from __future__ import annotations

import json
import logging
from typing import Any, Protocol

from datapilot.domain.reports.report_summary import ReportSummary
from datapilot.infrastructure.model.explanation_validator import (
    ungrounded_numbers,
)
from datapilot.infrastructure.model.failure_classification import (
    classify_auxiliary_model_failure,
)
from datapilot.services.report_assembler import display_value

_LOGGER = logging.getLogger("datapilot.report_summary")


class ReportSummarizer(Protocol):
    """报告解读模型调用协议（由 ModelGateway 实现，测试注入假实现）。"""

    def summarize_report(
        self, report_summary_json: str, *, timeout_seconds: int = 90
    ) -> Any: ...


def build_summary_payload(
    *,
    slot_results: list[dict],
    period: dict | None = None,
    current_date: str | None = None,
) -> tuple[dict, list[float]]:
    """构造模型输入（受限数值摘要）与数字溯源集合。

    slot_results 元素：{"slot_id", "name", "current", "previous", "change"}。
    返回 (payload, numeric_values)：payload 里是展示口径值；
    numeric_values 同时含原始值与展示值（±0.01 容差匹配两种写法）。
    """
    slots_payload: list[dict] = []
    numeric: list[float] = []
    seen: set[float] = set()
    numeric_by_slot: dict[str, list[float]] = {}

    def _add(value: float | None, target: list[float]) -> float | None:
        if value is None:
            return None
        for candidate in (value, display_value(value)):
            if candidate is None:
                continue
            if candidate not in target:
                target.append(candidate)
            if candidate not in seen:
                seen.add(candidate)
                numeric.append(candidate)
        return display_value(value)

    for s in slot_results:
        slot_numeric: list[float] = []
        change = s.get("change")
        change_display = _add(change, slot_numeric)
        change_abs = abs(change) if change is not None else None
        change_abs_display = _add(change_abs, slot_numeric)
        slots_payload.append(
            {
                "slot_id": s["slot_id"],
                "name": s["name"],
                "current": _add(s.get("current"), slot_numeric),
                "previous": _add(s.get("previous"), slot_numeric),
                "change_pct": change_display,
                "change_abs_pct": change_abs_display,
            }
        )
        numeric_by_slot[s["slot_id"]] = slot_numeric

    payload: dict = {
        "slots": slots_payload,
        "numeric_values": numeric,
        "numeric_by_slot": numeric_by_slot,
    }
    if period is not None:
        payload["period"] = period
    if current_date is not None:
        payload["current_date"] = current_date
    return payload, numeric


class ReportSummaryService:
    def __init__(
        self,
        gateway: ReportSummarizer | None = None,
        *,
        timeout_seconds: int = 90,
    ) -> None:
        self._gateway = gateway
        self._timeout_seconds = timeout_seconds

    def generate_and_validate(
        self,
        *,
        report_id: str,
        slot_results: list[dict],
        period: dict | None = None,
        current_date: str | None = None,
    ) -> tuple[ReportSummary | None, str | None, dict | None]:
        """尝试生成并校验报告解读。

        Returns:
            (ReportSummary, None, prompt_meta)      —— 校验通过
            (None, reason, prompt_meta | None)      —— 降级：
                no_model / model_timeout / model_error / validation_failed
            prompt_meta = {"prompt_id", "prompt_version", "prompt_hash"}（BR-121 留痕）
        """
        if not slot_results or self._gateway is None:
            return None, "no_model", None

        payload, _numeric_values = build_summary_payload(
            slot_results=slot_results, period=period, current_date=current_date
        )
        numeric_by_slot = payload["numeric_by_slot"]

        try:
            model_payload = {k: v for k, v in payload.items() if k != "numeric_by_slot"}
            result = self._gateway.summarize_report(
                json.dumps(model_payload, ensure_ascii=False),
                timeout_seconds=self._timeout_seconds,
            )
        except Exception as exc:  # noqa: BLE001 - 任何网关异常 → 降级
            reason, error_kind = classify_auxiliary_model_failure(exc)
            _LOGGER.warning(
                "report_summary_gateway_failed",
                extra={
                    "event": "report_summary_gateway_failed",
                    "report_id": report_id,
                    "error_type": type(exc).__name__,
                    "error_kind": error_kind,
                    "timeout_seconds": self._timeout_seconds,
                },
            )
            return None, reason, None

        prompt_meta = {
            "prompt_id": result.prompt_id,
            "prompt_version": result.prompt_version,
            "prompt_hash": result.prompt_sha256,
        }

        try:
            summary = ReportSummary.model_validate_json(result.raw_text)
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning(
                "report_summary_parse_failed",
                extra={
                    "event": "report_summary_parse_failed",
                    "report_id": report_id,
                    "error_type": type(exc).__name__,
                },
            )
            return None, "model_error", prompt_meta

        # 结构校验：恰好覆盖请求槽位，不创造新指标（BR-116）
        requested = [s["slot_id"] for s in slot_results]
        got = [sec.slot_id for sec in summary.sections]
        if sorted(got) != sorted(requested) or len(got) != len(set(got)):
            _LOGGER.warning(
                "report_summary_structure_failed",
                extra={"event": "report_summary_structure_failed", "report_id": report_id},
            )
            return None, "validation_failed", prompt_meta

        # 数字按槽位校验（±0.01，BR-115）：一段失败不牵连其他合法段落，
        # 且不能引用其他指标的数字。结构错误仍在上方整份拒绝。
        valid_sections = []
        failed_slots: list[str] = []
        for sec in summary.sections:
            missing = ungrounded_numbers(
                sec.text, numeric_by_slot.get(sec.slot_id, [])
            )
            if missing:
                failed_slots.append(sec.slot_id)
                _LOGGER.warning(
                    "report_summary_slot_validation_failed",
                    extra={
                        "event": "report_summary_slot_validation_failed",
                        "report_id": report_id,
                        "slot_id": sec.slot_id,
                        "ungrounded_count": len(missing),
                        "allowed_number_count": len(
                            numeric_by_slot.get(sec.slot_id, [])
                        ),
                    },
                )
            else:
                valid_sections.append(sec)

        if not valid_sections:
            return None, "validation_failed", prompt_meta
        if failed_slots:
            return (
                summary.model_copy(update={"sections": valid_sections}),
                "partial_validation_failed",
                prompt_meta,
            )

        return summary, None, prompt_meta
