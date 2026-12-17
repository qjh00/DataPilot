"""DP-107 unit: FR-068 环比与比值计算（TC-RP-03，BR-113）。

规则：
- 环比 =（本期 − 上期）÷ 上期 × 100%，四舍五入保留 1 位小数
  （ROUND_HALF_UP 真·四舍五入，不是银行家舍入）
- 上期为 0 / 任一期间无数据 → None（界面显示"-"）
- 比值 = 分子聚合 ÷ 分母聚合 × scale；除零或缺值 → None

期望值手工核算，禁止用被测函数生成对照。
"""

from __future__ import annotations

import pytest

from datapilot.domain.reports.slot_matching import ReportSlot
from datapilot.services.report_service import (
    change_pct,
    compute_ratio,
    compute_slot_value,
)


class TestChangePct:
    def test_increase(self) -> None:
        # (500-150)/150*100 = 233.333… → 233.3
        assert change_pct(500.0, 150.0) == 233.3

    def test_decrease(self) -> None:
        assert change_pct(80.0, 100.0) == -20.0

    def test_half_up_rounding_not_bankers(self) -> None:
        # (449-400)/400*100 = 12.25 → 四舍五入 12.3（银行家舍入会得 12.2，不允许）
        assert change_pct(449.0, 400.0) == 12.3

    def test_previous_zero_returns_none(self) -> None:
        assert change_pct(100.0, 0.0) is None

    def test_previous_none_returns_none(self) -> None:
        assert change_pct(100.0, None) is None

    def test_current_none_returns_none(self) -> None:
        assert change_pct(None, 30.0) is None


class TestComputeRatio:
    def test_scale_one(self) -> None:
        assert compute_ratio(1000.0, 8.0, 1) == 125.0

    def test_scale_hundred(self) -> None:
        # 3 ÷ 7 × 100 = 42.857…（不预先舍入，展示层处理）
        assert compute_ratio(3.0, 7.0, 100) == pytest.approx(42.857142857)

    def test_divide_by_zero_returns_none(self) -> None:
        assert compute_ratio(5.0, 0.0, 100) is None

    def test_missing_numerator(self) -> None:
        assert compute_ratio(None, 4.0, 100) is None

    def test_missing_denominator(self) -> None:
        assert compute_ratio(2.0, None, 1) is None


class TestComputeSlotValue:
    def test_simple_slot_takes_value(self) -> None:
        slot = ReportSlot(
            slot_id="T-01", name="销售额", kind="simple",
            matched=True, field_mapping={"amount": "f1"}, missing_roles=(),
        )
        assert compute_slot_value(slot, {"value": 500.0}) == 500.0

    def test_simple_slot_missing_value(self) -> None:
        slot = ReportSlot(
            slot_id="T-01", name="销售额", kind="simple",
            matched=True, field_mapping={"amount": "f1"}, missing_roles=(),
        )
        assert compute_slot_value(slot, {"value": None}) is None

    def test_ratio_slot_scale_one(self) -> None:
        # T-03 客单价 scale=1：500 ÷ 2 = 250
        slot = ReportSlot(
            slot_id="T-03", name="客单价", kind="ratio",
            matched=True,
            field_mapping={"amount": "f1", "order_id": "f2"}, missing_roles=(),
        )
        assert compute_slot_value(slot, {"numerator": 500.0, "denominator": 2.0}) == 250.0

    def test_ratio_slot_scale_hundred(self) -> None:
        # T-05 退货率 scale=100：3 ÷ 7 × 100
        slot = ReportSlot(
            slot_id="T-05", name="退货率", kind="ratio",
            matched=True,
            field_mapping={"refund_qty": "f4", "sales_qty": "f3"}, missing_roles=(),
        )
        value = compute_slot_value(slot, {"numerator": 3.0, "denominator": 7.0})
        assert value == pytest.approx(42.857142857)
