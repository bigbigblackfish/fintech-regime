"""页眉交易日：当天是交易日用当天，否则用不晚于当天的最新交易日。"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def _shanghai():
    try:
        return ZoneInfo("Asia/Shanghai")
    except ZoneInfoNotFoundError:
        # Windows 上未装 tzdata 时，中国标准时间无夏令时，用固定东八区。
        return timezone(timedelta(hours=8))


def shanghai_today(now: datetime | None = None) -> date:
    zone = _shanghai()
    local = now or datetime.now(zone)
    if local.tzinfo is None:
        local = local.replace(tzinfo=zone)
    return local.astimezone(zone).date()


def display_trade_date(today: date, latest_trading_day: date | None) -> date:
    """latest_trading_day 为日历里不晚于 today 的最大交易日。

    当天是交易日时，该值等于 today。休市时它是上一个交易日。
    日历没有覆盖到 today 时，工作日仍用当天，周末退到最近的周五。
    """
    if latest_trading_day is not None and latest_trading_day <= today:
        return latest_trading_day
    cur = today
    while cur.weekday() >= 5:
        cur -= timedelta(days=1)
    return cur
