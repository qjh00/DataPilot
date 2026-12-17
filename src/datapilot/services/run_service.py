"""DP-008：运行状态机服务。

每次状态迁移在单事务内完成：读取当前状态 -> 校验合法迁移 -> 乐观锁更新 ->
追加事件。非法迁移抛 InvalidTransition，由编排层捕获后置 FAILED。
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from datapilot.domain.runs.run_state import (
    TERMINAL_STATES,
    InvalidTransition,
    RunState,
    assert_transition,
)
from datapilot.infrastructure.db.connection import connect_metadata, transaction
from datapilot.repositories.run_repository import RunRepository

logger = logging.getLogger(__name__)


class RunNotFoundError(Exception):
    """运行不存在。"""

    def __init__(self, run_id: str) -> None:
        super().__init__(f"运行不存在: {run_id}")
        self.run_id = run_id


class RunService:
    def __init__(self, metadata_db_path: Path) -> None:
        self._db_path = metadata_db_path

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with connect_metadata(self._db_path) as conn:
            return RunRepository(conn).get_run(run_id)

    def get_run_with_events(
        self,
        run_id: str,
        *,
        include_question: bool = False,
    ) -> dict[str, Any] | None:
        with connect_metadata(self._db_path) as conn:
            repo = RunRepository(conn)
            run = repo.get_run(run_id)
            if run is None:
                return None
            turn = repo.get_turn(run["turn_id"])
            run["session_id"] = turn["session_id"] if turn else None
            # UI10 FR-23/27：完整原问题只在调用方完成会话归属判断后附带；
            # 普通共享数据集可见性不等于可读其他用户的会话正文。
            if include_question:
                run["question"] = turn["user_question"] if turn else None
            run["events"] = repo.list_events(run_id)
            run["feedback"] = repo.get_feedback(run_id)  # DP-044：FR-053 反馈只增字段
            return run

    def transition(
        self,
        run_id: str,
        to_state: RunState,
        *,
        event_type: str,
        message_code: str | None = None,
        payload: dict[str, Any] | None = None,
        fields: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """执行一次合法状态迁移并写事件，单事务。返回迁移后的 run。"""
        with connect_metadata(self._db_path) as conn:
            with transaction(conn):
                repo = RunRepository(conn)
                run = repo.get_run(run_id)
                if run is None:
                    raise RunNotFoundError(run_id)
                current = RunState(run["state"])
                assert_transition(current, to_state)
                if fields:
                    repo.update_run_fields(run_id, **fields)
                ok = repo.transition_state(run_id, current.value, to_state.value)
                if not ok:
                    refreshed = repo.get_run(run_id)
                    raise InvalidTransition(
                        f"状态迁移冲突: {current.value} -> {to_state.value}"
                        f", 当前={refreshed['state'] if refreshed else '缺失'}"
                    )
                sequence = repo.next_event_sequence(run_id)
                repo.append_event(
                    run_id=run_id,
                    sequence=sequence,
                    event_type=event_type,
                    from_state=current.value,
                    to_state=to_state.value,
                    message_code=message_code,
                    payload=payload or {},
                )
                run = repo.get_run(run_id)
        return run  # type: ignore[return-value]

    def recover_stale_runs(self) -> int:
        """启动恢复：将残留非终态运行标记为 FAILED(RECOVERED_AFTER_CRASH)。

        注意：PENDING_CLARIFICATION 是终态（等用户补充），不需要恢复。
        """
        recovered = 0
        with connect_metadata(self._db_path) as conn:
            repo = RunRepository(conn)
            stale = repo.list_non_terminal_runs()
            for item in stale:
                run_id = item["id"]
                current = RunState(item["state"])
                if current in TERMINAL_STATES:
                    continue
                if current == RunState.PENDING_CLARIFICATION:
                    continue  # 澄清态是终态，不需要 crash 恢复
                assert_transition(current, RunState.FAILED)
                with transaction(conn):
                    repo.update_run_fields(
                        run_id,
                        error_code="RECOVERED_AFTER_CRASH",
                        error_detail="进程重启，运行未完成",
                    )
                    repo.transition_state(run_id, current.value, RunState.FAILED.value)
                    sequence = repo.next_event_sequence(run_id)
                    repo.append_event(
                        run_id=run_id,
                        sequence=sequence,
                        event_type="run.recovered",
                        from_state=current.value,
                        to_state=RunState.FAILED.value,
                        message_code="RECOVERED_AFTER_CRASH",
                        payload={},
                    )
                recovered += 1
        if recovered:
            logger.warning("恢复 %d 个崩溃残留运行为 FAILED", recovered)
        return recovered
