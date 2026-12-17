"""DP-106：FR-068 报告周期计算（纯函数，BR-111）。

- 自然周 = 周一 00:00:00 ~ 周日 23:59:59（ISO 周，周一为一周开始）
- 自然月 = 月初 ~ 月末
- 默认周期 = 上一完整自然周/月
- 环比期 = 紧邻的前一个等长周期（按天数平移）

纯确定性程序：只用 datetime 标准库，不访问数据库、不调模型、不执行 SQL。
日期按天粒度计算（date），时刻边界由查询层用 date() 归一化处理。
"""

from __future__ import annotations

from datetime import date, timedelta


class PeriodError(ValueError):
    """周期参数非法（受控，带可读消息）。"""


def previous_period(period_type: str, today: date) -> tuple[date, date]:
    """返回 today 所在周期的上一完整周期 (start, end)。

    - week：上一完整自然周（周一~周日）；today 是周一/周日均取其上一周
    - month：上一完整自然月（月初~月末）
    """
    if period_type == "week":
        this_monday = today - timedelta(days=today.isoweekday() - 1)
        end = this_monday - timedelta(days=1)
        start = end - timedelta(days=6)
        return start, end
    if period_type == "month":
        first_of_month = today.replace(day=1)
        end = first_of_month - timedelta(days=1)
        start = end.replace(day=1)
        return start, end
    raise PeriodError(f"不支持的周期类型: {period_type!r}（仅支持 week/month）")


def validate_period(period_start: date, period_end: date) -> None:
    """起止合法性校验：start 不得晚于 end（单日周期允许）。"""
    if period_start > period_end:
        raise PeriodError(
            f"周期起止非法：开始 {period_start.isoformat()} 晚于结束 {period_end.isoformat()}"
        )


def comparison_period(period_start: date, period_end: date) -> tuple[date, date]:
    """返回环比期 (start, end)：紧邻 period 之前的等长周期（按天数平移）。"""
    validate_period(period_start, period_end)
    days = (period_end - period_start).days + 1
    end = period_start - timedelta(days=1)
    start = end - timedelta(days=days - 1)
    return start, end
