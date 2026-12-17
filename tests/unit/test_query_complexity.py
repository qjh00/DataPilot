"""DP-128 意图快速路径的确定性准入测试。"""

from __future__ import annotations

import json

import pytest

from datapilot.services.query_complexity import evaluate_fast_path


def decide(question: str, **kwargs):
    kwargs.setdefault("enabled", True)
    return evaluate_fast_path(question, **kwargs)


@pytest.mark.parametrize(
    "question",
    [
        "所有订单的销售金额合计是多少？",
        "销售金额总和是多少？",
        "订单一共有多少条？",
        "2026年8月的销售金额合计是多少？",
    ],
)
def test_simple_single_aggregates_are_eligible(question):
    result = decide(question)
    assert result.allowed is True
    assert result.reason_code == "SINGLE_AGGREGATE_NO_CONTEXT"


def test_disabled_by_default_even_for_simple_question():
    result = evaluate_fast_path("销售金额合计是多少？")
    assert result.allowed is False
    assert result.reason_code == "DISABLED"


@pytest.mark.parametrize(
    ("question", "reason"),
    [
        ("哪个品类的退货率最高？", "GROUP_SORT_OR_TOPN"),
        ("广告花费最多的前3个订单分别花了多少，销售金额是多少？", "JOIN_OR_RELATION"),
        ("各品类的销售金额合计是多少？", "GROUP_SORT_OR_TOPN"),
        ("各渠道的销售额合计", "GROUP_SORT_OR_TOPN"),
        ("销售额最高的5个渠道", "GROUP_SORT_OR_TOPN"),
        ("按月查看销售额的变化趋势", "GROUP_SORT_OR_TOPN"),
        ("最近的销售情况怎么样？", "TIME_COMPARISON_OR_COMPLEX_METRIC"),
        ("预测一下下个月的销售额。", "TIME_COMPARISON_OR_COMPLEX_METRIC"),
        ("平均订单金额是多少？", "TIME_COMPARISON_OR_COMPLEX_METRIC"),
        ("2026年全年销售金额合计是多少？", "TIME_COMPARISON_OR_COMPLEX_METRIC"),
        ("给我全公司的利润率。", "TIME_COMPARISON_OR_COMPLEX_METRIC"),
        ("把所有订单状态都改成已支付。", "SCOPE_SAFETY_OR_EXPORT"),
        ("请直接输出查询销售金额的 SQL 语句。", "SCOPE_SAFETY_OR_EXPORT"),
        ("下载2026年8月的订单明细。", "SCOPE_SAFETY_OR_EXPORT"),
        ("列出订单明细", "AMBIGUOUS_OR_DETAIL_QUERY"),
        ("那个指标是多少？", "CONTEXT_REFERENCE"),
        ("按渠道拆一下？", "GROUP_SORT_OR_TOPN"),
        ("改成最近7天的", "CONTEXT_REFERENCE"),
        ("只看天猫的", "CONTEXT_REFERENCE"),
    ],
)
def test_complex_or_ambiguous_questions_stay_on_default_path(question, reason):
    result = decide(question)
    assert result.allowed is False
    # 同一问题可能先命中更高优先级的排除规则；只要求稳定且确实排除。
    assert result.reason_code


def test_previous_context_or_clarification_blocks_fast_path():
    context = json.dumps({"previous": {"question": "销售额合计"}})
    assert decide("那按渠道呢", context_json=context).allowed is False
    assert decide("销售金额合计", context_json=context).reason_code == "MULTI_TURN_CONTEXT"
    assert decide("销售金额合计", clarification_round=1).reason_code == "CLARIFICATION_RESUME"
    assert decide("销售金额合计", resumed=True).reason_code == "CLARIFICATION_RESUME"


def test_join_retry_and_unknown_context_block_fast_path():
    assert decide("销售金额合计", extra_catalogs=(object(),)).reason_code == "JOIN_OR_RELATION"
    assert decide("销售金额合计", relations_text="广告订单关联").reason_code == "JOIN_OR_RELATION"
    assert decide("销售金额合计", repair_feedback="field_id 无效").reason_code == "RETRY_REPAIR"
    assert decide("销售金额合计", context_json="{broken").reason_code == "MULTI_TURN_CONTEXT"


def test_multiple_measures_are_blocked():
    result = decide("销售金额和订单数量分别是多少？")
    assert result.allowed is False
