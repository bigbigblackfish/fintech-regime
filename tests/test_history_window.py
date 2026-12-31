"""行情窗口：默认 12 个月，最多 36 个月。"""
from datetime import date

from history_window import MAX_HISTORY_MONTHS, history_start


def test_default_is_twelve_months_including_this_month():
    assert history_start(date(2026, 10, 18)) == date(2025, 11, 1)


def test_thirty_six_months_is_the_wide_window():
    assert history_start(date(2026, 10, 18), 36) == date(2023, 11, 1)


def test_more_than_thirty_six_months_stays_at_the_cap():
    assert history_start(date(2026, 10, 18), 70) == history_start(date(2026, 10, 18), MAX_HISTORY_MONTHS)
