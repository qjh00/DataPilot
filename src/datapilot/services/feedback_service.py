"""DP-044：用户反馈服务（FR-053）。

反馈是只读旁路记录（BR-035）：只做校验、存储与审计，不改变任何分析行为，
不进入提示词与查询链路。状态闸门（BR 可评价状态）只在此处定义，API 层不重复硬编码。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from datapilot.infrastructure.db.connection import connect_metadata, transaction
from datapilot.repositories.run_repository import RunRepository
from datapilot.services.run_service import RunNotFoundError

# Q1=A：可评价状态仅出结果终态（SUCCEEDED/EMPTY，FR-053「对结果标记」）
RATEABLE_STATES: frozenset[str] = frozenset({"SUCCEEDED", "EMPTY"})

_RATINGS: frozenset[str] = frozenset({"useful", "useless"})
_REASONS: frozenset[str] = frozenset(
    {"metric_error", "data_error", "irrelevant", "other", "unclassified"}
)
UNCLASSIFIED = "unclassified"


class FeedbackNotAvailableError(Exception):
    """当前 run 状态不允许提交反馈（EX-032）。"""


class FeedbackValidationError(ValueError):
    """rating/reason 枚举非法（EX-033，服务端第二道校验）。"""


def normalize_reason(rating: str, reason: str | None) -> str | None:
    """BR-034 枚举归一化：

    - rating 必须合法；
    - 「有用」reason 固定 None（不适用，传入也忽略）；
    - 「无用」未选原因 → 记 unclassified（PRD 验收 2）；选了则必须是合法枚举。
    """
    if rating not in _RATINGS:
        raise FeedbackValidationError(f"评价取值不合法: {rating!r}")
    if rating == "useful":
        return None
    if reason is None:
        return UNCLASSIFIED
    if reason not in _REASONS:
        raise FeedbackValidationError(f"原因取值不合法: {reason!r}")
    return reason


class FeedbackService:
    def __init__(self, metadata_db_path: Path) -> None:
        self._db_path = metadata_db_path

    def submit_feedback(
        self, run_id: str, rating: str, reason: str | None = None
    ) -> dict[str, Any]:
        """覆盖式提交反馈（Q2=A）并记审计事件（BR-036），单事务。"""
        normalized = normalize_reason(rating, reason)  # 先校验入参，再触库

        with connect_metadata(self._db_path) as conn:
            with transaction(conn):
                repo = RunRepository(conn)
                run = repo.get_run(run_id)
                if run is None:
                    raise RunNotFoundError(run_id)
                if run["state"] not in RATEABLE_STATES:
                    raise FeedbackNotAvailableError(
                        "当前状态不允许评价，仅查询完成后的结果可反馈"
                    )
                record = repo.upsert_feedback(
                    run_id=run_id, rating=rating, reason=normalized
                )
                repo.append_event(
                    run_id=run_id,
                    sequence=repo.next_event_sequence(run_id),
                    event_type="feedback.submitted",
                    from_state=None,
                    to_state=None,
                    message_code=None,
                    payload={"rating": rating, "reason": normalized},
                )
                return record
