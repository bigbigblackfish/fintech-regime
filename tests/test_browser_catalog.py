"""数据浏览器：分类清单与查询形态。不连库。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages"))

from core.browser_catalog import (  # noqa: E402
    BrowserBadRequest,
    browser_catalog,
    instrument_search_sql,
    plan_bars,
    plan_series,
    points_from_value_rows,
    resolve,
)
from core.crossasset_targets import load_indicators as load_cross  # noqa: E402
from core.gyzq_model import (  # noqa: E402
    CLOSE_HMM,
    CURVE_VERSION,
    CURVE_YIELDS,
    LIQ_VERSION,
    SURPRISE_VERSION,
    US_10Y,
)
from core.macro_targets import load_indicators as load_macro  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def _sql(series_id: str) -> str:
    return plan_series([series_id], None, None)[0]["sql"]


def test_seven_categories_and_gap():
    body = browser_catalog()
    assert [item["id"] for item in body["categories"]] == [
        "equity", "breadth", "macro", "cross", "valuation", "flow", "gyzq",
    ]
    names = [item["name"] for item in body["unavailable"]]
    assert "北向资金" in names


def test_macro_codes_axis_and_release_date():
    codes = {item["code"] for item in load_macro()}
    catalog_codes = set()
    for group in browser_catalog()["categories"][2]["groups"]:
        for series in group["series"]:
            catalog_codes.add(series["id"].split(".", 1)[1])
    assert catalog_codes == codes
    plan = plan_series(["macro.600020013"], "2024-01-01", None)[0]
    assert plan["axis"] == "release_date"
    assert "dwd.macro_indicator" in plan["sql"]
    assert "release_date" in plan["sql"]
    assert "max_memory_usage = 250000000" in plan["sql"]
    assert "max_threads = 1" in plan["sql"]


def test_crossasset_symbols_and_spread_note():
    codes = {item["code"] for item in load_cross()}
    cross = next(item for item in browser_catalog()["categories"] if item["id"] == "cross")
    bond = next(group for group in cross["groups"] if group["id"] == "bond")
    commodity = next(group for group in cross["groups"] if group["id"] == "commodity")
    assert commodity["layout"] == "small"
    assert "xa.1330025173" not in {series["id"] for series in bond["series"]}
    seen = set()
    for group in cross["groups"]:
        for series in group["series"]:
            spec = resolve(series["id"])
            if spec and spec.get("kind") == "bar" and str(spec.get("symbol", "")).startswith("JY:"):
                seen.add(spec["symbol"].split(":", 1)[1])
    assert seen == codes
    spread = plan_series(["xa.spread_5y_1y"], None, None)[0]
    assert "JY:600020009" in spread["sql"] or spread["params"]["leg_hi"] == "JY:600020009"
    assert spread["params"]["leg_lo"] == "JY:600020005"
    assert "国元数据" in spread["note"]
    assert "dwd.bar_daily" in spread["sql"]
    assert "market_bar" not in spread["sql"]


def test_gyzq_names_stay_apart_from_formal_symbol():
    close = resolve("gyzq.close.hs300")
    assert close["asset_name"] == "沪深300"
    assert close["asset_name"] in CLOSE_HMM
    yields = [resolve(f"gyzq.yield.{slug}")["asset_name"] for slug in ("cn1y", "cn5y", "cn10y", "cn30y")]
    assert yields == CURVE_YIELDS
    assert resolve("gyzq.yield.us10y")["asset_name"] == US_10Y
    assert resolve("gyzq.curve")["version"] == CURVE_VERSION
    assert resolve("gyzq.liquidity")["version"] == LIQ_VERSION
    assert resolve("gyzq.surprise")["version"] == SURPRISE_VERSION
    sql = _sql("gyzq.close.hs300")
    assert "dwd.gyzq_asset_daily" in sql
    assert "000300.SH" not in sql


def test_query_shape_guards():
    breadth = _sql("breadth.n_advancers")
    assert "ods.market_breadth" in breadth
    assert "argMax" in breadth
    assert "FINAL" not in breadth
    bars = plan_bars(["000300.SH"], None, None)[0]
    assert bars["needs_dim"] is True
    assert "dwd.bar_daily" in bars["sql"]
    assert "symbol = %(sym)s" in bars["sql"]
    lite = plan_bars(["LITE:HS300"], None, None)[0]
    assert lite["needs_dim"] is False
    assert lite["params"]["sym"] == "LITE:HS300"
    flow = plan_series(["flow.600519"], None, None)[0]
    assert flow["engine"] == "mysql"
    assert flow["shape"] == "measures"
    assert "ods_fund_flow_daily" in flow["sql"]
    assert flow["params"]["code"] == "600519"
    search, _params = instrument_search_sql("茅台", ["EQUITY"])
    assert "dim_instrument" in search
    assert "market_bar" not in search
    text = (ROOT / "packages/core/browser_catalog.py").read_text(encoding="utf-8")
    assert "FROM ods.market_bar FINAL" not in text


def test_rejects_unknown_and_too_many():
    with pytest.raises(BrowserBadRequest):
        plan_series(["macro.nope"], None, None)
    with pytest.raises(BrowserBadRequest):
        plan_series(["a", "b", "c", "d", "e"], None, None)
    with pytest.raises(BrowserBadRequest):
        plan_series(["flow.12"], None, None)
    with pytest.raises(BrowserBadRequest):
        plan_bars(["LITE:NOPE"], None, None)
    with pytest.raises(BrowserBadRequest):
        plan_bars(["000300.SH"], "2024/01/01", None)


def test_points_reverse_descending_rows():
    rows = [{"d": "2024-01-03", "value": 3}, {"d": "2024-01-01", "value": 1}]
    assert points_from_value_rows(rows) == [
        {"date": "2024-01-01", "value": 1.0},
        {"date": "2024-01-03", "value": 3.0},
    ]
