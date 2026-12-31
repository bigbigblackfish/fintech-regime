"""宏观披露周期：月/季不得按日频 3 天判定。"""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages"))

from core.base_catalog import build_catalog  # noqa: E402
from core.macro_disclosure import (  # noqa: E402
    assess_macro_band,
    expected_period_end,
    statutory_release_day,
)


def test_monthly_statutory_and_expected():
    assert statutory_release_day(date(2026, 9, 30), "M") == date(2026, 10, 10)
    assert expected_period_end(date(2026, 10, 30), "M") == date(2026, 9, 30)
    assert expected_period_end(date(2026, 10, 9), "M") == date(2026, 8, 31)


def test_quarterly_expected_after_oct20():
    assert statutory_release_day(date(2026, 9, 30), "Q") == date(2026, 10, 20)
    assert expected_period_end(date(2026, 10, 30), "Q") == date(2026, 9, 30)
    assert expected_period_end(date(2026, 10, 19), "Q") == date(2026, 6, 30)


def test_monthly_band_not_lag_30_days_on_period_end():
    """统计期停在月末时，若已过披露且序列齐全 → 已更新（月频），不是落后30天。"""
    asof = date(2026, 10, 30)
    series = [
        {
            "indicator_code": "pmi",
            "period_end": date(2026, 9, 30),
            "release_date": date(2026, 10, 10),
            "stat_source": "NBS",
            "rows": 40,
            "earliest": date(2023, 1, 31),
        },
        {
            "indicator_code": "cpi",
            "period_end": date(2026, 9, 30),
            "release_date": date(2026, 10, 10),
            "stat_source": "NBS",
            "rows": 40,
            "earliest": date(2023, 1, 31),
        },
    ]
    band = assess_macro_band(asof, "M", series)
    assert band["status"] == "已更新（月频）"
    assert "落后30天" not in band["status"]
    assert "次月 10 日" in band["note"]


def test_monthly_partial_and_daily_still_lags():
    asof = date(2026, 10, 30)
    monthly = assess_macro_band(asof, "M", [
        {"indicator_code": "a", "period_end": date(2026, 9, 30), "release_date": date(2026, 10, 10),
         "rows": 10, "earliest": date(2023, 1, 31), "stat_source": "NBS"},
        {"indicator_code": "b", "period_end": date(2026, 8, 31), "release_date": date(2026, 9, 10),
         "rows": 10, "earliest": date(2023, 1, 31), "stat_source": "NBS"},
    ])
    assert monthly["status"].startswith("部分更新")
    daily = assess_macro_band(asof, "D", [
        {"indicator_code": "bond10y", "period_end": date(2026, 9, 30),
         "release_date": date(2026, 9, 30), "rows": 900,
         "earliest": date(2023, 1, 3), "stat_source": "CCDC"},
    ])
    assert daily["status"] == "落后30天"


def test_build_catalog_splits_macro_bands():
    asof = date(2026, 10, 30)
    mysql_sets = [
        {
            "key": "ods_macro_series", "frequency": "D",
            "indicator_code": "600020013", "indicator_name": "中债10Y",
            "stat_source": "中央国债登记结算有限公司",
            "rows": 935, "earliest": date(2023, 1, 3),
            "period_end": date(2026, 9, 30), "release_date": date(2026, 9, 30),
        },
        {
            "key": "ods_macro_series", "frequency": "M",
            "indicator_code": "110166523", "indicator_name": "PMI",
            "stat_source": "国家统计局",
            "rows": 40, "earliest": date(2023, 1, 31),
            "period_end": date(2026, 9, 30), "release_date": date(2026, 10, 10),
        },
        {
            "key": "ods_macro_series", "frequency": "Q",
            "indicator_code": "110252269", "indicator_name": "GDP",
            "stat_source": "国家统计局",
            "rows": 14, "earliest": date(2023, 3, 31),
            "period_end": date(2026, 6, 30), "release_date": date(2026, 9, 20),
        },
    ]
    body = build_catalog([], [], mysql_sets, asof=asof, loaded_servers=[])
    names = [i["name"] for i in body["items"] if i["category"] == "宏观"]
    assert names == ["宏观·日频", "宏观·月度", "宏观·季度"]
    by_name = {i["name"]: i for i in body["items"] if i["category"] == "宏观"}
    assert by_name["宏观·日频"]["status"] == "落后30天"
    assert by_name["宏观·月度"]["status"] == "已更新（月频）"
    assert "落后披露" in by_name["宏观·季度"]["status"]
