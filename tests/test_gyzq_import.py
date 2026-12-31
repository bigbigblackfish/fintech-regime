"""主办方导入的纯函数。不连接数据库。"""
from core.gyzq_import import (
    asset_type_of, leading_number, month_starts, parse_day, parse_research_name, parse_tweet_dt,
)


def test_asset_type_map():
    assert asset_type_of("中国权益") == "INDEX"
    assert asset_type_of("外汇") == "FX"
    assert asset_type_of("全球债券") == "BOND"
    assert asset_type_of("大宗商品") == "COMMODITY"
    assert asset_type_of("另类") == "COMMODITY"


def test_tweet_datetime():
    assert parse_tweet_dt("2026/7/17 17:18:24") == "2026-07-17 17:18:24"
    assert parse_tweet_dt("2026/7/7 15:13:02") == "2026-07-07 15:13:02"
    assert parse_tweet_dt("2026-07-17 17:18:24") is None


def test_month_starts_cover_end_month():
    spans = month_starts("2023-08-31", "2023-10-01")
    assert spans[0] == ("2023-08-01", "2023-09-01")
    assert spans[-1] == ("2023-10-01", "2023-11-01")


def test_day_and_number():
    assert parse_day("2024-01-02") == "2024-01-02"
    assert parse_day("2024/1/2") is None
    assert leading_number("36.3(初值35.9)") == 36.3
    assert leading_number("初值") is None
    assert leading_number(None) is None


def test_research_name():
    day, org, title = parse_research_name("2024-05-02-机构H-资金流看全球-2024年4月回顾.md")
    assert day == "2024-05-02"
    assert org == "机构H"
    assert title.startswith("资金流看全球")
