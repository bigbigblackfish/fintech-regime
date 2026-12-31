"""GYZQ 分类溯源的纯逻辑部分。不访问数据库，夹具全部内置。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages"))

from core import gyzq_provenance as prov  # noqa: E402
from core.gyzq_import import SOURCE_BASELINE  # noqa: E402


def _bridge_row(name, code, category, asset_type, status="ok"):
    return {
        "asset_name": name,
        "wind_code": code,
        "category": category,
        "asset_type": asset_type,
        "field_name": "close" if category != "全球债券" else "yield",
        "status": status,
    }


BRIDGE_FIXTURE = [
    _bridge_row("沪深300", "000300.SH", "中国权益", "INDEX"),
    _bridge_row("中证1000", "000852.SH", "中国权益", "INDEX"),
    _bridge_row("标普500", "SPX.GI", "全球权益", "INDEX"),
    _bridge_row("比特币BTC", "BTCUSDT.BIN", "另类", "COMMODITY"),
    _bridge_row("美元指数DXY", "USDX.FX", "外汇", "FX"),
    _bridge_row("中国10年国债收益率", "S0059749", "全球债券", "BOND"),
    _bridge_row("全球高收益债", "", "全球债券", "BOND", status="缺失"),
]


def test_pct_formats_and_blank():
    assert prov.pct(7, 9) == "77.8%"
    assert prov.pct(6, 39) == "15.4%"
    assert prov.pct(0, 0) == "—"
    assert prov.pct(39, 39) == "100.0%"


def test_consumers_cover_every_source_baseline_dataset():
    assert {item["id"] for item in SOURCE_BASELINE} == set(prov.CONSUMERS)


def test_archive_only_datasets_are_indicator_and_code():
    displayed = {k for k, v in prov.CONSUMERS.items() if v[0]}
    assert displayed == {
        "asset_price", "macro_calendar", "news_corpus", "social_tweet",
        "fut_turnover", "wechat", "research_md",
    }
    assert len(displayed) == 7


def test_category_map_counts_and_missing():
    rows = prov.category_map(BRIDGE_FIXTURE)
    by_key = {(r["category"], r["asset_type"]): r for r in rows}
    assert by_key[("中国权益", "INDEX")]["assets"] == 2
    assert by_key[("另类", "COMMODITY")]["assets"] == 1
    assert by_key[("全球债券", "BOND")]["assets"] == 1
    assert by_key[("全球债券", "BOND")]["missing"] == 1
    assert rows[0]["category"] == "中国权益"  # 按标的数降序
    assert sum(r["assets"] for r in rows) == 6
    assert sum(r["missing"] for r in rows) == 1


def test_model_series_count_is_eleven():
    # 6 收盘 + 4 国债收益率 + 美国10年参考
    assert prov.model_series_count() == 11


def test_contract_key_only_maps_registered():
    assert set(prov._CONTRACT_KEY.values()) == {"asset_price", "news_corpus", "research_md"}
