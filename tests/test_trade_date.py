"""页眉交易日：当天与最新交易日二选一。"""
from datetime import date, datetime, timezone

from trade_date import display_trade_date, shanghai_today


def test_trading_day_uses_today():
    today = date(2026, 11, 4)
    assert display_trade_date(today, today) == today


def test_holiday_uses_latest_trading_day():
    today = date(2026, 11, 7)
    assert display_trade_date(today, date(2026, 11, 6)) == date(2026, 11, 6)


def test_future_calendar_day_is_ignored():
    today = date(2026, 11, 4)
    assert display_trade_date(today, date(2026, 11, 5)) == today


def test_missing_calendar_rolls_weekend_only():
    assert display_trade_date(date(2026, 11, 8), None) == date(2026, 11, 6)
    assert display_trade_date(date(2026, 11, 4), None) == date(2026, 11, 4)


def test_shanghai_today_uses_shanghai_date():
    # 北京时间 11 月 4 日 07:30，对应 UTC 前一日 23:30
    now = datetime(2026, 11, 3, 23, 30, tzinfo=timezone.utc)
    assert shanghai_today(now) == date(2026, 11, 4)
