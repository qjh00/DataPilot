"""DP-079 单元测试：评估看板统计纯函数（FR-065 / BR-068~069）。

TDD 先红后绿：先写分组、率值、汇总断言，再实现 evaluation_repository。
口径：分组与终态以 domain/runs/run_state.py 状态机为唯一权威。
"""

from __future__ import annotations

import pytest

from datapilot.domain.runs.run_state import TERMINAL_STATES, RunState
from datapilot.repositories.evaluation_repository import (
    GROUP_KEYS,
    compute_rate,
    feedback_reason_bucket,
    group_for_state,
    summarize_states,
)


class TestGroupForState:
    @pytest.mark.parametrize(
        ("state", "expected"),
        [
            ("SUCCEEDED", "succeeded"),
            ("EMPTY", "succeeded"),
            ("REFUSED", "refused"),
            ("FAILED", "failed"),
            ("TIMED_OUT", "failed"),
            ("PENDING_CLARIFICATION", "pending_clarification"),
            ("CREATED", "in_progress"),
            ("PARSING", "in_progress"),
            ("GENERATING", "in_progress"),
            ("VALIDATING", "in_progress"),
            ("EXECUTING", "in_progress"),
            ("VERIFYING", "in_progress"),
        ],
    )
    def test_known_states_map_to_groups(self, state: str, expected: str) -> None:
        assert group_for_state(state) == expected

    @pytest.mark.parametrize("state", ["WEIRD_STATE", "", "succeeded"])
    def test_unknown_state_falls_back_to_other(self, state: str) -> None:
        # 状态值大小写敏感（枚举值均为大写）；未知值兜底 other，不崩溃
        assert group_for_state(state) == "other"

    def test_covers_all_run_states_without_other(self) -> None:
        # 分组表必须完整覆盖状态机 12 个状态，且都不落入 other 兜底
        for state in RunState:
            assert group_for_state(state.value) != "other"

    def test_state_group_table_has_no_stray_states(self) -> None:
        from datapilot.repositories import evaluation_repository as mod

        known = {state.value for state in RunState}
        assert set(mod._STATE_GROUP) == known


class TestComputeRate:
    def test_normal_rate_rounded_to_4_decimals(self) -> None:
        assert compute_rate(2, 5) == 0.4
        assert compute_rate(1, 3) == 0.3333

    def test_zero_denominator_returns_none(self) -> None:
        # BR-068：分母为 0 返回 null（页面显示「—」），不返回 0% 误导
        assert compute_rate(0, 0) is None
        assert compute_rate(3, 0) is None


class TestSummarizeStates:
    def test_groups_and_rates(self) -> None:
        counts = {
            "SUCCEEDED": 2,
            "EMPTY": 1,
            "REFUSED": 1,
            "TIMED_OUT": 1,
            "FAILED": 1,
            "PENDING_CLARIFICATION": 2,
            "CREATED": 1,
            "PARSING": 1,
        }
        summary = summarize_states(counts)
        assert summary["groups"] == {
            "succeeded": 3,
            "refused": 1,
            "pending_clarification": 2,
            "failed": 2,
            "in_progress": 2,
            "other": 0,
        }
        assert summary["total"] == 10
        # 终态 = TERMINAL_STATES 口径：3 成功 + 1 拒答 + 2 失败 = 6
        assert summary["terminal"] == 6
        assert summary["success_rate"] == 0.5

    def test_empty_counts_zero_structure(self) -> None:
        summary = summarize_states({})
        assert summary["total"] == 0
        assert summary["terminal"] == 0
        assert summary["success_rate"] is None
        assert set(summary["groups"]) == set(GROUP_KEYS)
        assert all(value == 0 for value in summary["groups"].values())

    def test_unknown_state_counted_but_not_in_rate(self) -> None:
        summary = summarize_states({"SUCCEEDED": 1, "WEIRD": 3})
        assert summary["groups"]["other"] == 3
        assert summary["total"] == 4
        assert summary["terminal"] == 1
        assert summary["success_rate"] == 1.0

    def test_pending_clarification_not_in_terminal(self) -> None:
        # BR-069：PENDING_CLARIFICATION 非终态，不入成功率分母
        summary = summarize_states({"SUCCEEDED": 1, "PENDING_CLARIFICATION": 9})
        assert summary["terminal"] == 1
        assert summary["success_rate"] == 1.0

    def test_terminal_groups_match_state_machine(self) -> None:
        from datapilot.repositories import evaluation_repository as mod

        expected = {group_for_state(state.value) for state in TERMINAL_STATES}
        assert set(mod._TERMINAL_GROUPS) == expected == {
            "succeeded",
            "refused",
            "failed",
        }


class TestFeedbackReasonBucket:
    def test_none_maps_to_unclassified(self) -> None:
        assert feedback_reason_bucket(None) == "unclassified"

    def test_known_reason_passes_through(self) -> None:
        assert feedback_reason_bucket("metric_error") == "metric_error"
