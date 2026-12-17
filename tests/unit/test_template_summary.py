"""QA-02：确定性查询摘要不得虚构系统返回上限。"""
from __future__ import annotations

from datapilot.services.explanation_service import _template_summary


def _system_limit_metadata() -> dict:
    return {
        "row_count_semantics_version": 1,
        "answer_total_row_count": None,
        "answer_total_known": False,
        "truncation_reason": "SYSTEM_LIMIT",
        "user_limit": None,
    }


def test_system_limit_summary_uses_actual_returned_capacity_at_100() -> None:
    summary = _template_summary(
        100,
        100,
        True,
        _system_limit_metadata(),
    )

    assert "结果超过 100 行" in summary
    assert "仅显示前 100 行" in summary
    assert "答案总数未知" in summary
    assert "500 行" not in summary


def test_system_limit_summary_keeps_default_500_wording() -> None:
    summary = _template_summary(
        500,
        500,
        True,
        _system_limit_metadata(),
    )

    assert "结果超过 500 行" in summary
    assert "仅显示前 500 行" in summary
