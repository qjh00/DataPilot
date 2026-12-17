"""DP-014：解释服务主入口。

职责编排：
1. 调 gateway.explain() → 拿模型生成的解释文本
2. 从 raw_text 解析 ExplanationResult
3. 调 ExplanationValidator.validate_numbers_grounded() → 数字溯源校验
4. 成功 → 返回 ExplanationResult
5. 任何失败 → 返回降级原因字符串（让上层写 DegradedExplanation）

设计原则：**解释失败不影响查询成功状态**（架构 AR-T11）。
本服务只做"生成 + 校验"，不写数据库——写库由调用方 orchestrator 负责。
"""

from __future__ import annotations

import logging
from typing import Any

from datapilot.domain.evidence.explanation import ExplanationResult
from datapilot.infrastructure.model.explanation_validator import (
    validate_explanation_grounded,
)
from datapilot.infrastructure.model.failure_classification import (
    classify_auxiliary_model_failure,
)
from datapilot.infrastructure.model.gateway import ModelGateway

_LOGGER = logging.getLogger("datapilot.explanation")


def _template_summary(
    row_count: int,
    total_row_count: int,
    truncated: bool,
    metadata: dict[str, Any] | None = None,
) -> str:
    """程序侧摘要（确定性生成，无模型参与）。

    DP-130：优先使用明确的新口径；旧记录不把旧 total 猜测成答案总数。
    metadata 可来自 table 结果或终态事件。
    """
    if metadata and metadata.get("row_count_semantics_version") == 1:
        reason = metadata.get("truncation_reason")
        answer_total = metadata.get("answer_total_row_count")
        if reason == "USER_LIMIT":
            limit = metadata.get("user_limit") or row_count
            detail = f"按要求显示前 {limit} 项，范围之外仍有候选结果"
        elif reason == "SYSTEM_LIMIT":
            if answer_total is not None:
                detail = f"已显示前 {row_count} 行，符合条件共 {answer_total} 行"
            else:
                detail = f"结果超过 {row_count} 行，仅显示前 {row_count} 行，答案总数未知"
        else:
            detail = f"结果共 {answer_total if answer_total is not None else row_count} 行"
        return f"查询完成：{detail}。请核对表格数据与证据口径。"

    if metadata is not None:
        return (
            f"查询完成：本次返回 {row_count} 行；旧记录的完整行数口径未登记。"
            "请核对表格数据与证据口径。"
        )

    # 兼容既有直接调用（没有元数据参数的单元测试/旧调用方）。
    base = f"查询完成：结果共 {row_count} 行"
    if truncated:
        base += f"，旧记录总数口径未登记，当前返回 {row_count} 行"
    base += "。请核对表格数据与证据口径。"
    return base


def _coverage_notice_from_summary(summary: dict[str, Any]) -> str:
    """优先使用摘要生成的完整说明；测试/旧构造只有 coverage 时也能补齐。"""
    explicit = summary.get("coverage_notice")
    if isinstance(explicit, str) and explicit:
        return explicit

    coverage = summary.get("coverage")
    if not isinstance(coverage, dict):
        return ""
    mode = coverage.get("mode")
    total = coverage.get("total_rows")
    provided = coverage.get("provided_rows")
    omitted = coverage.get("omitted_rows", 0)
    if not isinstance(total, int) or not isinstance(provided, int):
        return ""
    if total == 0:
        return "覆盖范围：结果为 0 行，未提供维度—数值事实。"
    if mode == "all_rows":
        return (
            f"覆盖范围：本次全部 {total} 行；"
            "已提供全部行的维度—数值对应关系。"
        )
    if isinstance(omitted, int) and omitted > 0:
        return (
            f"覆盖范围：仅依据前 {provided} 行样例，其余行未逐行解读；"
            "未提供行的维度—数值对应关系不可推断，"
            "禁止把未命名数值分配给维度。"
        )
    return (
        f"覆盖范围：仅提供前 {provided} 行样例；"
        "未提供的维度—数值对应关系不可推断，禁止把未命名数值分配给维度。"
    )


class ExplanationService:
    def __init__(
        self,
        gateway: ModelGateway | None = None,
        *,
        timeout_seconds: int = 90,
    ) -> None:
        self._gateway = gateway
        self._timeout_seconds = timeout_seconds

    def generate_and_validate(
        self,
        *,
        run_id: str,
        user_question: str,
        summary: dict[str, Any],
        on_model_call=None,
    ) -> tuple[ExplanationResult | None, str | None]:
        """尝试生成并校验解释。

        Returns:
            (ExplanationResult, None) —— 成功，返回校验过的解释
            (None, reason_string)      —— 降级，reason 是 "model_timeout" / "model_error" / "validation_failed" / "no_model"
        """
        # EMPTY 结果直接跳过（由 orchestrator 层先过滤，这里兜底）
        if bool(summary.get("is_empty")) or int(summary.get("row_count", 0)) == 0:
            return None, "no_model"  # 让 orchestrator 写 skipped

        # Gateway 不存在 → 跳过
        if self._gateway is None:
            return None, "no_model"

        # 1. 调 gateway.explain
        import time

        started = time.perf_counter()
        try:
            result = self._gateway.explain(
                user_question,
                summary,
                timeout_seconds=self._timeout_seconds,
            )
        except Exception as exc:  # noqa: BLE001 - 任何异常 → 降级
            if on_model_call is not None:
                try:
                    on_model_call(
                        duration_ms=int((time.perf_counter() - started) * 1000),
                        error_code=getattr(exc, "code", "MODEL_CALL_FAILED"),
                    )
                except Exception:  # noqa: BLE001 - 观测不得影响降级
                    pass
            reason, error_kind = classify_auxiliary_model_failure(exc)
            _LOGGER.warning(
                "explanation_gateway_failed",
                extra={
                    "event": "explanation_gateway_failed",
                    "run_id": run_id,
                    "error_type": type(exc).__name__,
                    "error_kind": error_kind,
                    "duration_ms": int((time.perf_counter() - started) * 1000),
                    "timeout_seconds": self._timeout_seconds,
                },
            )
            return None, reason

        if on_model_call is not None:
            try:
                on_model_call(
                    duration_ms=result.duration_ms,
                    usage=result.usage,
                    prompt_id=result.prompt_id,
                    prompt_version=result.prompt_version,
                    prompt_sha256=result.prompt_sha256,
                )
            except Exception:  # noqa: BLE001 - 观测不得影响解释降级
                pass

        # 2. 解析 ExplanationResult
        try:
            exp = ExplanationResult.model_validate_json(result.raw_text)
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning(
                "explanation_parse_failed",
                extra={
                    "event": "explanation_parse_failed",
                    "run_id": run_id,
                    "error_type": type(exc).__name__,
                },
            )
            return None, "model_error"

        # 3. 数字白名单 + 数字—维度映射校验。
        # 旧摘要没有新事实结构时，校验器保持原有纯数字集合行为。
        citation_values = [citation.value for citation in exp.numeric_citations or []]
        if not validate_explanation_grounded(
            summary=summary,
            summary_text=exp.summary or "",
            observations=exp.observations or [],
            citation_values=citation_values,
        ):
            _LOGGER.warning(
                "explanation_validation_failed",
                extra={"event": "explanation_validation_failed", "run_id": run_id},
            )
            return None, "validation_failed"

        # FR-39：覆盖口径由程序确定性补充，不依赖模型自觉，也不改提示词。
        # 只对新摘要追加；旧调用方/历史缓存结构保持原样。
        coverage_notice = _coverage_notice_from_summary(summary)
        if coverage_notice:
            observations = list(exp.observations or [])
            if coverage_notice not in observations:
                observations.append(coverage_notice)
            exp = exp.model_copy(update={"observations": observations})

        return exp, None
