"""行情查询的月份窗口。

库里按月分区大约有 70 个月。分析用最近 12 个月，最多放到 36 个月。
下界取该月 1 日，便于按 toYYYYMM(trade_date) 整月跳过更早的分区。
"""
from __future__ import annotations

from datetime import date

DEFAULT_HISTORY_MONTHS = 12
MAX_HISTORY_MONTHS = 36


def clamp_history_months(months: int) -> int:
    return min(max(int(months), 1), MAX_HISTORY_MONTHS)


def history_start(today: date, months: int = DEFAULT_HISTORY_MONTHS) -> date:
    """含本月在内的最近 months 个自然月的月初。months 超过 36 时按 36 算。"""
    span = clamp_history_months(months)
    index = today.year * 12 + (today.month - 1) - (span - 1)
    year, month0 = divmod(index, 12)
    return date(year, month0 + 1, 1)
