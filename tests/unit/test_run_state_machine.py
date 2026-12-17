"""DP-008 单元测试：服务端运行状态机合法迁移与非法迁移拒绝。"""

from __future__ import annotations

import pytest

from datapilot.domain.runs.run_state import (
    InvalidTransition,
    RunState,
    assert_transition,
)

TERMINAL = {
    RunState.SUCCEEDED,
    RunState.EMPTY,
    RunState.REFUSED,
    RunState.TIMED_OUT,
    RunState.FAILED,
}


def test_terminal_flag_matches_terminal_set() -> None:
    for state in RunState:
        assert state.is_terminal() is (state in TERMINAL)


VALID_TRANSITIONS = [
    (RunState.CREATED, RunState.PARSING),
    (RunState.CREATED, RunState.REFUSED),
    (RunState.CREATED, RunState.FAILED),
    (RunState.PARSING, RunState.GENERATING),
    (RunState.PARSING, RunState.REFUSED),
    (RunState.PARSING, RunState.FAILED),
    (RunState.GENERATING, RunState.VALIDATING),
    (RunState.GENERATING, RunState.FAILED),
    (RunState.VALIDATING, RunState.EXECUTING),
    (RunState.VALIDATING, RunState.REFUSED),
    (RunState.VALIDATING, RunState.FAILED),
    (RunState.EXECUTING, RunState.VERIFYING),
    (RunState.EXECUTING, RunState.TIMED_OUT),
    (RunState.EXECUTING, RunState.FAILED),
    (RunState.VERIFYING, RunState.SUCCEEDED),
    (RunState.VERIFYING, RunState.EMPTY),
    (RunState.VERIFYING, RunState.FAILED),
]


@pytest.mark.parametrize("frm,to", VALID_TRANSITIONS)
def test_valid_transitions_are_allowed(frm: RunState, to: RunState) -> None:
    assert_transition(frm, to)  # 不抛即通过


INVALID_TRANSITIONS = [
    # 终态不得再迁移
    (RunState.SUCCEEDED, RunState.PARSING),
    (RunState.EMPTY, RunState.SUCCEEDED),
    (RunState.REFUSED, RunState.PARSING),
    (RunState.TIMED_OUT, RunState.VERIFYING),
    (RunState.FAILED, RunState.PARSING),
    # 不得跳跃阶段
    (RunState.CREATED, RunState.SUCCEEDED),
    (RunState.CREATED, RunState.EXECUTING),
    (RunState.PARSING, RunState.EXECUTING),
    (RunState.PARSING, RunState.SUCCEEDED),
    (RunState.GENERATING, RunState.EXECUTING),
    (RunState.GENERATING, RunState.SUCCEEDED),
    (RunState.VALIDATING, RunState.SUCCEEDED),
    (RunState.EXECUTING, RunState.SUCCEEDED),
    # 不得回退
    (RunState.VERIFYING, RunState.CREATED),
    (RunState.EXECUTING, RunState.PARSING),
    # 执行中不得拒答（拒答应在校验前）
    (RunState.EXECUTING, RunState.REFUSED),
]


@pytest.mark.parametrize("frm,to", INVALID_TRANSITIONS)
def test_invalid_transitions_raise(frm: RunState, to: RunState) -> None:
    with pytest.raises(InvalidTransition):
        assert_transition(frm, to)


def test_transition_to_same_state_is_not_implicitly_allowed() -> None:
    # 状态迁移必须显式；自环（如 PARSING→PARSING）不允许，避免重复事件
    with pytest.raises(InvalidTransition):
        assert_transition(RunState.PARSING, RunState.PARSING)
