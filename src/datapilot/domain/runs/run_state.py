"""DP-008：服务端运行状态机。

只允许状态机表里声明的迁移；终态不得再迁移。状态迁移由 RunService 在
事务内执行，每次迁移写一条 run_events。
"""

from __future__ import annotations

from enum import StrEnum


class RunState(StrEnum):
    CREATED = "CREATED"
    PARSING = "PARSING"
    PENDING_CLARIFICATION = "PENDING_CLARIFICATION"  # DP-013：挂起等待用户澄清回答
    GENERATING = "GENERATING"
    VALIDATING = "VALIDATING"
    EXECUTING = "EXECUTING"
    VERIFYING = "VERIFYING"
    SUCCEEDED = "SUCCEEDED"
    EMPTY = "EMPTY"
    REFUSED = "REFUSED"
    TIMED_OUT = "TIMED_OUT"
    FAILED = "FAILED"

    def is_terminal(self) -> bool:
        return self in TERMINAL_STATES


# 终态：进入后不得再迁移
TERMINAL_STATES: frozenset[RunState] = frozenset(
    {
        RunState.SUCCEEDED,
        RunState.EMPTY,
        RunState.REFUSED,
        RunState.TIMED_OUT,
        RunState.FAILED,
    }
)

# 合法迁移表（from -> 允许的 to 集合）。未列出的迁移一律非法。
VALID_TRANSITIONS: dict[RunState, frozenset[RunState]] = {
    RunState.CREATED: frozenset(
        {RunState.PARSING, RunState.REFUSED, RunState.FAILED}
    ),
    RunState.PARSING: frozenset(
        {RunState.GENERATING, RunState.PENDING_CLARIFICATION, RunState.REFUSED, RunState.FAILED}
    ),
    RunState.PENDING_CLARIFICATION: frozenset(
        {RunState.PARSING, RunState.REFUSED}
    ),
    RunState.GENERATING: frozenset({RunState.VALIDATING, RunState.FAILED}),
    RunState.VALIDATING: frozenset(
        {RunState.EXECUTING, RunState.REFUSED, RunState.FAILED}
    ),
    RunState.EXECUTING: frozenset(
        {RunState.VERIFYING, RunState.TIMED_OUT, RunState.FAILED}
    ),
    RunState.VERIFYING: frozenset(
        {RunState.SUCCEEDED, RunState.EMPTY, RunState.FAILED}
    ),
    RunState.SUCCEEDED: frozenset(),
    RunState.EMPTY: frozenset(),
    RunState.REFUSED: frozenset(),
    RunState.TIMED_OUT: frozenset(),
    RunState.FAILED: frozenset(),
}


class InvalidTransition(Exception):
    """非法状态迁移。"""


def assert_transition(frm: RunState, to: RunState) -> None:
    """校验 frm -> to 是否合法，非法则抛 InvalidTransition。"""
    allowed = VALID_TRANSITIONS.get(frm, frozenset())
    if to not in allowed:
        raise InvalidTransition(f"非法状态迁移: {frm.value} -> {to.value}")
