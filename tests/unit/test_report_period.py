"""DP-106 unit: FR-068 报告周期计算（TC-RP-01，BR-111）。

规则：
- 自然周 = 周一~周日（ISO 周）；自然月 = 月初~月末；默认取上一完整周期
- 环比期 = 紧邻的前一个等长周期（按天数平移）
- 起止倒挂抛 PeriodError

期望值由 Python 标准库（独立于被测实现）离线核算后硬编码，禁止用被测函数生成对照。
"""

from __future__ import annotations

from datetime import date

import pytest

from datapilot.domain.reports.period import (
    PeriodError,
    comparison_period,
    previous_period,
    validate_period,
)


class TestPreviousPeriodWeek:
    def test_midweek_previous_iso_week(self) -> None:
        # 2026-12-10 是周四（ISO 2026-W50），上一完整周 = 11-30(周一)~12-06(周日)
        assert previous_period("week", date(2026, 12, 10)) == (
            date(2026, 11, 30),
            date(2026, 12, 6),
        )

    def test_monday_cross_year_week(self) -> None:
        # 2026-01-05 是周一，上一完整周跨年 = 2025-12-29~2026-01-04
        assert previous_period("week", date(2026, 1, 5)) == (
            date(2025, 12, 29),
            date(2026, 1, 4),
        )

    def test_sunday_belongs_to_current_week(self) -> None:
        # 2027-01-03 是周日（仍属 ISO 2026-W53：2026-12-28~2027-01-03）
        # 上一完整周 = 2026-12-21~2026-12-27，不含跨年那周
        assert previous_period("week", date(2027, 1, 3)) == (
            date(2026, 12, 21),
            date(2026, 12, 27),
        )

    def test_always_monday_to_sunday(self) -> None:
        for day in range(1, 15):
            start, end = previous_period("week", date(2026, 12, day))
            assert start.isoweekday() == 1  # 周一
            assert end.isoweekday() == 7    # 周日
            assert (end - start).days == 6  # 完整 7 天


class TestPreviousPeriodMonth:
    def test_normal_month(self) -> None:
        assert previous_period("month", date(2026, 12, 10)) == (
            date(2026, 11, 1),
            date(2026, 11, 30),
        )

    def test_cross_year_month(self) -> None:
        assert previous_period("month", date(2026, 1, 5)) == (
            date(2025, 12, 1),
            date(2025, 12, 31),
        )

    def test_non_leap_february(self) -> None:
        assert previous_period("month", date(2026, 3, 1)) == (
            date(2026, 2, 1),
            date(2026, 2, 28),
        )

    def test_leap_february(self) -> None:
        assert previous_period("month", date(2028, 3, 1)) == (
            date(2028, 2, 1),
            date(2028, 2, 29),
        )

    def test_first_day_of_month(self) -> None:
        # 月初当天取上一完整月，不是当月
        assert previous_period("month", date(2026, 11, 1)) == (
            date(2026, 10, 1),
            date(2026, 10, 31),
        )


class TestPreviousPeriodErrors:
    def test_unsupported_period_type(self) -> None:
        with pytest.raises(PeriodError):
            previous_period("quarter", date(2026, 12, 10))

    def test_unsupported_type_week_variant(self) -> None:
        with pytest.raises(PeriodError):
            previous_period("day", date(2026, 12, 10))


class TestValidatePeriod:
    def test_start_after_end_rejected(self) -> None:
        with pytest.raises(PeriodError):
            validate_period(date(2026, 12, 7), date(2026, 12, 1))

    def test_single_day_allowed(self) -> None:
        validate_period(date(2026, 12, 10), date(2026, 12, 10))


class TestComparisonPeriod:
    def test_seven_day_period(self) -> None:
        # 2026-12-01~12-07（7 天）→ 环比期 2026-11-24~11-30（紧邻前 7 天）
        assert comparison_period(date(2026, 12, 1), date(2026, 12, 7)) == (
            date(2026, 11, 24),
            date(2026, 11, 30),
        )

    def test_thirty_day_month(self) -> None:
        # 2026-11-01~11-30（30 天）→ 2026-10-02~10-31（30 天，10 月 31 天）
        assert comparison_period(date(2026, 11, 1), date(2026, 11, 30)) == (
            date(2026, 10, 2),
            date(2026, 10, 31),
        )

    def test_leap_february_length(self) -> None:
        # 2028-02-01~02-29（29 天）→ 2028-01-03~01-31（29 天）
        assert comparison_period(date(2028, 2, 1), date(2028, 2, 29)) == (
            date(2028, 1, 3),
            date(2028, 1, 31),
        )

    def test_single_day_period(self) -> None:
        assert comparison_period(date(2026, 12, 10), date(2026, 12, 10)) == (
            date(2026, 12, 9),
            date(2026, 12, 9),
        )

    def test_start_after_end_rejected(self) -> None:
        with pytest.raises(PeriodError):
            comparison_period(date(2026, 12, 7), date(2026, 12, 1))

    def test_comparison_always_equal_length(self) -> None:
        for start, end in [
            (date(2026, 12, 1), date(2026, 12, 7)),
            (date(2026, 1, 1), date(2026, 3, 31)),
            (date(2028, 2, 1), date(2028, 2, 29)),
        ]:
            c_start, c_end = comparison_period(start, end)
            assert (end - start).days == (c_end - c_start).days
            assert c_end < start  # 紧邻其前，不重叠
