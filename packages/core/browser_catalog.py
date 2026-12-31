"""数据浏览器的分类清单与只读查询计划。

序列标识只接受白名单。行情读 ``dwd.bar_daily``，按代码点查。
宏观横轴用发布日。一次最多四条、每条最多 2000 个点。
"""
from __future__ import annotations

import re
from typing import Any

POINT_CAP = 2000
MAX_SERIES = 4
_CH_SETTINGS = "SETTINGS max_memory_usage = 250000000, max_threads = 1"
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SERIES_ID = re.compile(r"^[a-z0-9._]{1,64}$")
_FLOW_ID = re.compile(r"^flow\.(\d{6})$")
_DIM_SYMBOL = re.compile(r"^[0-9A-Z]{4,16}\.[A-Z]{2,4}$")

_BREADTH_COL = frozenset({
    "n_advancers", "n_decliners", "n_unchanged", "n_limit_up", "n_limit_down",
    "pct_above_ma20", "pct_above_ma60", "median_ret_1d", "mean_ret_1d",
    "amount_total",
})
_VAL_COL = frozenset({"pe", "pb", "pe_percentile", "pb_percentile"})
_ASSET = frozenset({"EQUITY", "INDEX"})
_GYZQ_FIELD = frozenset({"close_value", "yield_value"})

# 与 configs/macro_targets.json 的 code 对齐，短名只用于图例。
_MACRO = [
    ("600020013", "中债10年", "%", "D", "rates"),
    ("601280005", "SHIBOR 3个月", "%", "D", "rates"),
    ("110166523", "制造业PMI", "指数", "M", "pmi"),
    ("110210612", "非制造业PMI", "指数", "M", "pmi"),
    ("110255493", "CPI同比", "%", "M", "inflation"),
    ("191001533", "CPI环比", "%", "M", "inflation"),
    ("110251401", "PPI同比", "%", "M", "inflation"),
    ("110111409", "M1同比", "%", "M", "money_pct"),
    ("110111411", "M2同比", "%", "M", "money_pct"),
    ("150006354", "社融存量同比", "%", "M", "money_pct"),
    ("150000075", "社融增量", "亿元", "M", "money_level"),
    ("150001443", "新增人民币贷款", "亿元", "M", "money_level"),
    ("110000255", "工业增加值同比", "%", "M", "activity"),
    ("110003918", "社零同比", "%", "M", "activity"),
    ("110252269", "GDP同比", "%", "Q", "gdp"),
]

# 与 configs/crossasset_targets.json 的 code 对齐。symbol 为 JY:{code}。
_CROSS = [
    ("110253785", "美元兑人民币", "CNY/USD", "fx", "overlay"),
    ("1330025173", "伦敦金", "USD/oz", "commodity", "small"),
    ("1085340045", "布伦特", "USD/bbl", "commodity", "small"),
    ("1030120001", "LME铜", "USD/ton", "commodity", "small"),
    ("600020005", "中债1年", "%", "bond", "overlay"),
    ("600020009", "中债5年", "%", "bond", "overlay"),
]

_LITE = [
    ("LITE:HS300", "沪深300（公开）", "收盘", "lite_equity"),
    ("LITE:CN2Y", "中债2年（公开）", "%", "lite_yield"),
    ("LITE:US10Y", "美债10年（公开）", "%", "lite_yield"),
    ("LITE:DTWEXBGS", "广义美元", "指数", "lite_fx"),
    ("LITE:DXY", "美元指数（快照）", "指数", "lite_fx"),
    ("LITE:USDCNY", "美元兑人民币（快照）", "CNY/USD", "lite_fx"),
    ("LITE:USDJPY", "美元兑日元（快照）", "JPY/USD", "lite_fx"),
    ("LITE:GC", "伦敦金（公开）", "USD/oz", "lite_cmd"),
    ("LITE:CAD", "铜（公开）", "水平", "lite_cmd"),
    ("LITE:CL", "布伦特（公开）", "USD/bbl", "lite_cmd"),
]

_GYZQ_CLOSE = [
    ("hs300", "沪深300", "沪深300"),
    ("spx", "标普500", "标普500"),
    ("dxy", "美元指数", "美元指数DXY"),
    ("gold", "伦敦金", "伦敦金现货指数"),
    ("copper", "COMEX铜", "COMEX铜期货"),
    ("btc", "比特币", "比特币BTC"),
]
_GYZQ_YIELD = [
    ("cn1y", "中国1年", "中国1年国债收益率"),
    ("cn5y", "中国5年", "中国5年国债收益率"),
    ("cn10y", "中国10年", "中国10年国债收益率"),
    ("cn30y", "中国30年", "中国30年国债收益率"),
    ("us10y", "美国10年（参考）", "美国10年期国债收益率"),
]

_CURVE_VERSION = "cn-spread-10y1y-v1"
_LIQ_VERSION = "fut-turnover-z-v1"
_SURPRISE_VERSION = "macro-surprise-gyzq-v1"

_LINE = ["line", "area", "bar"]
_STEP = ["step", "line", "bar"]


class BrowserBadRequest(ValueError):
    pass


def _bounds(column: str, start: str | None, end: str | None, params: dict) -> str:
    parts: list[str] = []
    if start:
        params["b_start"] = start
        parts.append(f"{column} >= %(b_start)s")
    if end:
        params["b_end"] = end
        parts.append(f"{column} <= %(b_end)s")
    if not parts:
        return ""
    return " AND " + " AND ".join(parts)


def _latest(inner: str) -> str:
    return (
        "SELECT * FROM ("
        + inner
        + f" ORDER BY d DESC LIMIT {POINT_CAP}"
        + ") ORDER BY d "
        + _CH_SETTINGS
    )


def parse_day(value: str | None, field: str) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if not _DAY.match(text):
        raise BrowserBadRequest(f"{field} 须为 YYYY-MM-DD")
    return text


def _like(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def normalize_symbol(raw: str) -> str:
    text = str(raw or "").strip()
    upper = text.upper()
    if upper.startswith("LITE:"):
        return "LITE:" + text.split(":", 1)[1].upper()
    if upper.startswith("JY:"):
        return "JY:" + text.split(":", 1)[1]
    return upper


def symbol_needs_dim(symbol: str) -> bool:
    return not (symbol.startswith("JY:") or symbol.startswith("LITE:"))


def _spec(
    series_id: str,
    name: str,
    unit: str,
    source: str,
    *,
    kind: str,
    chart: str,
    charts: list[str],
    axis: str = "trade_date",
    axis_label: str = "交易日",
    note: str = "",
    color: str = "",
    **params: Any,
) -> dict[str, Any]:
    item = {
        "id": series_id,
        "name": name,
        "unit": unit,
        "source": source,
        "axis": axis,
        "axis_label": axis_label,
        "chart": chart,
        "charts": list(charts),
        "note": note,
        "color": color,
        "kind": kind,
    }
    item.update(params)
    return item


def _build_specs() -> dict[str, dict[str, Any]]:
    specs: dict[str, dict[str, Any]] = {}

    def add(item: dict[str, Any]) -> None:
        specs[item["id"]] = item

    breadth = [
        ("n_advancers", "上涨家数", "家", "up"),
        ("n_decliners", "下跌家数", "家", "down"),
        ("n_unchanged", "平盘家数", "家", "flat"),
        ("n_limit_up", "涨停家数", "家", "up"),
        ("n_limit_down", "跌停家数", "家", "down"),
        ("pct_above_ma20", "站上20日均线", "%", ""),
        ("pct_above_ma60", "站上60日均线", "%", ""),
        ("median_ret_1d", "收益中位数", "%", ""),
        ("mean_ret_1d", "收益均值", "%", ""),
        ("amount_total", "成交额", "元", ""),
    ]
    for column, name, unit, color in breadth:
        add(_spec(
            f"breadth.{column}", name, unit, "ods.market_breadth",
            kind="breadth", column=column, color=color,
            chart="line", charts=list(_LINE),
        ))

    for code, name, unit, freq, _group in _MACRO:
        chart = "line" if freq == "D" else "step"
        charts = list(_LINE) if freq == "D" else list(_STEP)
        add(_spec(
            f"macro.{code}", name, unit, "dwd.macro_indicator",
            kind="macro", code=code, frequency=freq,
            chart=chart, charts=charts,
            axis="release_date", axis_label="发布日",
            note="横轴是发布日，不是统计期结束日。",
        ))

    for code, name, unit, _group, _layout in _CROSS:
        add(_spec(
            f"xa.{code}", name, unit, "dwd.bar_daily",
            kind="bar", symbol=f"JY:{code}",
            chart="line", charts=list(_LINE),
        ))
    add(_spec(
        "xa.spread_5y_1y", "中债5年减1年", "百分点", "dwd.bar_daily",
        kind="spread", hi="JY:600020009", lo="JY:600020005",
        chart="area", charts=["area", "line", "bar"],
        note="库内聚源中债5年与1年之差，不是国元数据的10年减1年。",
    ))

    for symbol, name, unit, _group in _LITE:
        add(_spec(
            f"lite.{symbol.split(':', 1)[1].lower()}", name, unit, "dwd.bar_daily",
            kind="bar", symbol=symbol,
            chart="line", charts=list(_LINE),
            note="公开源序列，不替代正式代码。",
        ))

    for column, name, unit, chart, charts in (
        ("pe", "市盈率", "倍", "line", _LINE),
        ("pb", "市净率", "倍", "line", _LINE),
        ("pe_percentile", "市盈率分位", "%", "area", ["area", "line"]),
        ("pb_percentile", "市净率分位", "%", "area", ["area", "line"]),
    ):
        add(_spec(
            f"val.{column}", name, unit, "ods_index_valuation_daily",
            kind="val", column=column, chart=chart, charts=list(charts),
            note="沪深300，代码 SH000300。",
        ))

    for slug, name, asset_name in _GYZQ_CLOSE:
        add(_spec(
            f"gyzq.close.{slug}", name, "收盘", "dwd.gyzq_asset_daily",
            kind="gyzq_level", asset_name=asset_name, field="close_value",
            chart="line", charts=list(_LINE),
            note="国元价格序列，不与正式代码或 LITE 合并。",
        ))
    for slug, name, asset_name in _GYZQ_YIELD:
        add(_spec(
            f"gyzq.yield.{slug}", name, "%", "dwd.gyzq_asset_daily",
            kind="gyzq_level", asset_name=asset_name, field="yield_value",
            chart="line", charts=list(_LINE),
            note="国元收益率序列。",
        ))
    add(_spec(
        "gyzq.curve", "中国10年减1年", "百分点", "ads.gyzq_curve",
        kind="gyzq_curve", version=_CURVE_VERSION,
        chart="area", charts=["area", "line", "bar"],
        note="国元曲线，中国10年减1年。与聚源5年减1年不是同一条。",
    ))
    add(_spec(
        "gyzq.turnover", "期货成交额", "万亿", "dwd.gyzq_fut_turnover",
        kind="gyzq_turnover", chart="line", charts=list(_LINE),
    ))
    add(_spec(
        "gyzq.liquidity", "成交额标准化", "z", "ads.gyzq_liquidity",
        kind="gyzq_liq", version=_LIQ_VERSION,
        chart="line", charts=list(_LINE),
        note="60 日标准化。空窗口留白。",
    ))
    add(_spec(
        "gyzq.surprise", "宏观意外合计", "合计", "ads.gyzq_surprise",
        kind="gyzq_surprise", version=_SURPRISE_VERSION,
        chart="bar", charts=["bar", "line"],
    ))
    return specs


_SPECS = _build_specs()
_BAR_NAMES = {
    spec["symbol"]: spec["name"]
    for spec in _SPECS.values()
    if spec.get("kind") == "bar" and spec.get("symbol")
}
_KNOWN_PREFIX = frozenset(_BAR_NAMES)


def known_bar_symbols() -> frozenset[str]:
    return _KNOWN_PREFIX


def bar_name(symbol: str) -> str:
    return _BAR_NAMES.get(symbol, "")


def resolve(series_id: str) -> dict[str, Any] | None:
    if series_id in _SPECS:
        return _SPECS[series_id]
    matched = _FLOW_ID.match(series_id)
    if not matched:
        return None
    code = matched.group(1)
    return _spec(
        series_id, code, "元", "ods_fund_flow_daily",
        kind="flow", code=code, chart="stack",
        charts=["stack", "line", "bar"],
        note="超大、大、中、小单净额。覆盖仅限已入库个股，不是全市场。",
    )


def parse_series_ids(raw_ids: list[str]) -> list[str]:
    found: list[str] = []
    for raw in raw_ids:
        for part in str(raw).split(","):
            text = part.strip()
            if text:
                found.append(text)
    if not found:
        raise BrowserBadRequest("缺少序列")
    ordered = list(dict.fromkeys(found))
    if len(ordered) > MAX_SERIES:
        raise BrowserBadRequest("一次最多 4 条序列")
    for series_id in ordered:
        if not _SERIES_ID.match(series_id) or resolve(series_id) is None:
            raise BrowserBadRequest("序列标识不正确")
    return ordered


def parse_bar_symbols(raw_symbols: list[str]) -> list[str]:
    found: list[str] = []
    for raw in raw_symbols:
        for part in str(raw).split(","):
            text = part.strip()
            if text:
                found.append(normalize_symbol(text))
    if not found:
        raise BrowserBadRequest("缺少代码")
    ordered = list(dict.fromkeys(found))
    if len(ordered) > MAX_SERIES:
        raise BrowserBadRequest("一次最多 4 条序列")
    for symbol in ordered:
        if symbol.startswith("JY:") or symbol.startswith("LITE:"):
            if symbol not in _KNOWN_PREFIX:
                raise BrowserBadRequest("不在已采集清单")
            continue
        if not _DIM_SYMBOL.match(symbol):
            raise BrowserBadRequest("代码格式不正确")
    return ordered


def parse_asset_types(raw: str) -> list[str]:
    parts = [part.strip().upper() for part in str(raw or "").split(",") if part.strip()]
    if not parts:
        return ["EQUITY", "INDEX"]
    if any(part not in _ASSET for part in parts):
        raise BrowserBadRequest("资产类型不正确")
    return parts


def _sql_breadth(spec: dict, start: str | None, end: str | None) -> tuple[str, dict]:
    column = spec["column"]
    if column not in _BREADTH_COL:
        raise BrowserBadRequest("序列标识不正确")
    params: dict[str, Any] = {}
    where = "1" + _bounds("trade_date", start, end, params)
    inner = (
        f"SELECT toString(trade_date) AS d, argMax({column}, computed_at) AS value "
        "FROM ods.market_breadth WHERE " + where + " GROUP BY trade_date"
    )
    return _latest(inner), params


def _sql_macro(spec: dict, start: str | None, end: str | None) -> tuple[str, dict]:
    params: dict[str, Any] = {"code": spec["code"]}
    where = "indicator_code = %(code)s" + _bounds("release_date", start, end, params)
    inner = (
        "SELECT toString(release_date) AS d, value AS value "
        "FROM dwd.macro_indicator WHERE " + where
    )
    return _latest(inner), params


def _sql_bar_symbol(symbol: str, start: str | None, end: str | None) -> tuple[str, dict]:
    params: dict[str, Any] = {"sym": symbol}
    where = "symbol = %(sym)s" + _bounds("trade_date", start, end, params)
    inner = (
        "SELECT toString(trade_date) AS d, open, high, low, close, amount, "
        "value_kind, asset_type FROM dwd.bar_daily WHERE " + where
    )
    return _latest(inner), params


def _sql_spread(spec: dict, start: str | None, end: str | None) -> tuple[str, dict]:
    params: dict[str, Any] = {"leg_hi": spec["hi"], "leg_lo": spec["lo"]}
    where = "1" + _bounds("a.trade_date", start, end, params)
    inner = (
        "SELECT toString(a.trade_date) AS d, a.close - b.close AS value "
        "FROM (SELECT trade_date, close FROM dwd.bar_daily WHERE symbol = %(leg_hi)s) AS a "
        "INNER JOIN (SELECT trade_date, close FROM dwd.bar_daily WHERE symbol = %(leg_lo)s) AS b "
        "ON a.trade_date = b.trade_date WHERE " + where
    )
    return _latest(inner), params


def _sql_val(spec: dict, start: str | None, end: str | None) -> tuple[str, dict]:
    column = spec["column"]
    if column not in _VAL_COL:
        raise BrowserBadRequest("序列标识不正确")
    params: dict[str, Any] = {}
    where = "index_code = 'SH000300'" + _bounds("trade_date", start, end, params)
    sql = (
        f"SELECT trade_date AS d, {column} AS value FROM ods_index_valuation_daily "
        f"WHERE {where} ORDER BY trade_date DESC LIMIT {POINT_CAP}"
    )
    return sql, params


def _sql_gyzq_level(spec: dict, start: str | None, end: str | None) -> tuple[str, dict]:
    field = spec["field"]
    if field not in _GYZQ_FIELD:
        raise BrowserBadRequest("序列标识不正确")
    params: dict[str, Any] = {"name": spec["asset_name"]}
    where = "asset_name = %(name)s" + _bounds("trade_date", start, end, params)
    inner = (
        f"SELECT toString(trade_date) AS d, {field} AS value "
        "FROM dwd.gyzq_asset_daily WHERE " + where
    )
    return _latest(inner), params


def _sql_gyzq_curve(spec: dict, start: str | None, end: str | None) -> tuple[str, dict]:
    params: dict[str, Any] = {"ver": spec["version"]}
    where = "model_version = %(ver)s" + _bounds("trade_date", start, end, params)
    inner = (
        "SELECT toString(trade_date) AS d, argMax(spread_10y_1y, computed_at) AS value "
        "FROM ads.gyzq_curve WHERE " + where + " GROUP BY trade_date"
    )
    return _latest(inner), params


def _sql_gyzq_turnover(start: str | None, end: str | None) -> tuple[str, dict]:
    params: dict[str, Any] = {}
    where = "1" + _bounds("trade_date", start, end, params)
    inner = (
        "SELECT toString(trade_date) AS d, turnover_trillion AS value "
        "FROM dwd.gyzq_fut_turnover WHERE " + where
    )
    return _latest(inner), params


def _sql_gyzq_liq(spec: dict, start: str | None, end: str | None) -> tuple[str, dict]:
    params: dict[str, Any] = {"ver": spec["version"]}
    where = "model_version = %(ver)s" + _bounds("trade_date", start, end, params)
    inner = (
        "SELECT toString(trade_date) AS d, argMax(zscore, computed_at) AS value "
        "FROM ads.gyzq_liquidity WHERE " + where + " GROUP BY trade_date"
    )
    return _latest(inner), params


def _sql_gyzq_surprise(spec: dict, start: str | None, end: str | None) -> tuple[str, dict]:
    params: dict[str, Any] = {"ver": spec["version"]}
    where = "model_version = %(ver)s" + _bounds("trade_date", start, end, params)
    inner = (
        "SELECT toString(trade_date) AS d, argMax(surprise_sum, computed_at) AS value "
        "FROM ads.gyzq_surprise WHERE " + where + " GROUP BY trade_date"
    )
    return _latest(inner), params


def _sql_flow(spec: dict, start: str | None, end: str | None) -> tuple[str, dict]:
    params: dict[str, Any] = {"code": spec["code"]}
    where = "security_code = %(code)s" + _bounds("trade_date", start, end, params)
    sql = (
        "SELECT trade_date AS d, super_large_net, large_net, medium_net, small_net "
        "FROM ods_fund_flow_daily WHERE " + where +
        f" ORDER BY trade_date DESC LIMIT {POINT_CAP}"
    )
    return sql, params


def _sql_for(spec: dict, start: str | None, end: str | None) -> tuple[str, dict, str]:
    kind = spec["kind"]
    if kind == "breadth":
        sql, params = _sql_breadth(spec, start, end)
        return sql, params, "value"
    if kind == "macro":
        sql, params = _sql_macro(spec, start, end)
        return sql, params, "value"
    if kind == "bar":
        sql, params = _sql_bar_symbol(spec["symbol"], start, end)
        return sql, params, "close"
    if kind == "spread":
        sql, params = _sql_spread(spec, start, end)
        return sql, params, "value"
    if kind == "val":
        sql, params = _sql_val(spec, start, end)
        return sql, params, "value"
    if kind == "gyzq_level":
        sql, params = _sql_gyzq_level(spec, start, end)
        return sql, params, "value"
    if kind == "gyzq_curve":
        sql, params = _sql_gyzq_curve(spec, start, end)
        return sql, params, "value"
    if kind == "gyzq_turnover":
        sql, params = _sql_gyzq_turnover(start, end)
        return sql, params, "value"
    if kind == "gyzq_liq":
        sql, params = _sql_gyzq_liq(spec, start, end)
        return sql, params, "value"
    if kind == "gyzq_surprise":
        sql, params = _sql_gyzq_surprise(spec, start, end)
        return sql, params, "value"
    if kind == "flow":
        sql, params = _sql_flow(spec, start, end)
        return sql, params, "measures"
    raise BrowserBadRequest("序列标识不正确")


def plan_series(raw_ids: list[str], start: str | None, end: str | None) -> list[dict[str, Any]]:
    start_day = parse_day(start, "start")
    end_day = parse_day(end, "end")
    plans = []
    for series_id in parse_series_ids(raw_ids):
        spec = resolve(series_id)
        assert spec is not None
        sql, params, shape = _sql_for(spec, start_day, end_day)
        plans.append({
            "id": spec["id"],
            "name": spec["name"],
            "unit": spec["unit"],
            "source": spec["source"],
            "axis": spec["axis"],
            "axis_label": spec["axis_label"],
            "chart": spec["chart"],
            "charts": spec["charts"],
            "note": spec.get("note") or "",
            "color": spec.get("color") or "",
            "engine": "mysql" if spec["kind"] in {"val", "flow"} else "ch",
            "shape": shape,
            "sql": sql,
            "params": params,
        })
    return plans


def plan_bars(raw_symbols: list[str], start: str | None, end: str | None) -> list[dict[str, Any]]:
    start_day = parse_day(start, "start")
    end_day = parse_day(end, "end")
    plans = []
    for symbol in parse_bar_symbols(raw_symbols):
        sql, params = _sql_bar_symbol(symbol, start_day, end_day)
        plans.append({
            "symbol": symbol,
            "name": bar_name(symbol),
            "needs_dim": symbol_needs_dim(symbol),
            "sql": sql,
            "params": params,
        })
    return plans


def instrument_search_sql(q: str, asset_types: list[str]) -> tuple[str, dict]:
    types = [item for item in asset_types if item in _ASSET] or ["EQUITY", "INDEX"]
    params: dict[str, Any] = {}
    holders = []
    for index, asset in enumerate(types):
        key = f"t{index}"
        params[key] = asset
        holders.append(f"%({key})s")
    where = f"asset_type IN ({', '.join(holders)})"
    text = str(q or "").strip()
    if text:
        params["q"] = _like(text)
        where += " AND (symbol LIKE %(q)s OR name LIKE %(q)s OR sec_code LIKE %(q)s)"
    sql = (
        "SELECT symbol, name, asset_type, exchange FROM dim_instrument WHERE "
        + where + " ORDER BY in_hs300 DESC, symbol LIMIT 30"
    )
    return sql, params


def flow_search_sql(q: str) -> tuple[str, dict]:
    params: dict[str, Any] = {}
    where = "1=1"
    text = str(q or "").strip()
    if text:
        params["q"] = _like(text)
        where = "security_code LIKE %(q)s OR security_name LIKE %(q)s"
    sql = (
        "SELECT security_code AS symbol, MAX(security_name) AS name "
        "FROM ods_fund_flow_daily WHERE " + where +
        " GROUP BY security_code ORDER BY symbol LIMIT 30"
    )
    return sql, params


def dim_lookup_sql(symbols: list[str]) -> tuple[str, dict]:
    params: dict[str, Any] = {}
    holders = []
    for index, symbol in enumerate(symbols):
        key = f"s{index}"
        params[key] = symbol
        holders.append(f"%({key})s")
    sql = (
        "SELECT symbol, name, asset_type FROM dim_instrument WHERE symbol IN ("
        + ", ".join(holders) + ")"
    )
    return sql, params


def num(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    if out != out or out in (float("inf"), float("-inf")):
        return None
    return out


def _ordered(rows: list[dict]) -> list[dict]:
    if _is_desc(rows):
        return list(reversed(rows))
    return list(rows)


def points_from_value_rows(rows: list[dict], value_key: str = "value") -> list[dict]:
    return [
        {"date": str(row.get("d") or "")[:10], "value": num(row.get(value_key))}
        for row in _ordered(rows)
    ]


def _is_desc(rows: list[dict]) -> bool:
    if len(rows) < 2:
        return False
    first = str(rows[0].get("d") or "")
    last = str(rows[-1].get("d") or "")
    return first > last


def bars_from_rows(rows: list[dict]) -> tuple[list[dict], str, str]:
    ordered = _ordered(rows)
    points = []
    for row in ordered:
        points.append({
            "date": str(row.get("d") or "")[:10],
            "open": num(row.get("open")),
            "high": num(row.get("high")),
            "low": num(row.get("low")),
            "close": num(row.get("close")),
            "amount": num(row.get("amount")),
        })
    kind = str((ordered[0].get("value_kind") if ordered else "") or "")
    asset = str((ordered[0].get("asset_type") if ordered else "") or "")
    return points, kind, asset


def unit_for_kind(value_kind: str) -> str:
    if value_kind == "YIELD":
        return "%"
    if value_kind == "LEVEL":
        return "水平"
    return "收盘"


_FLOW_MEASURES = (
    ("super_large_net", "超大单", "up"),
    ("large_net", "大单", "up"),
    ("medium_net", "中单", ""),
    ("small_net", "小单", "down"),
)


def measures_from_flow(rows: list[dict]) -> list[dict]:
    ordered = _ordered(rows)
    measures = []
    for key, name, color in _FLOW_MEASURES:
        measures.append({
            "name": name,
            "color": color,
            "points": [
                {"date": str(row.get("d") or "")[:10], "value": num(row.get(key))}
                for row in ordered
            ],
        })
    return measures


def _public_series(spec: dict) -> dict[str, Any]:
    item = {
        "id": spec["id"],
        "name": spec["name"],
        "unit": spec["unit"],
        "chart": spec["chart"],
        "charts": spec["charts"],
    }
    if spec.get("color"):
        item["color"] = spec["color"]
    if spec.get("note"):
        item["note"] = spec["note"]
    if spec.get("frequency"):
        item["frequency"] = spec["frequency"]
    return item


def _group(group_id: str, name: str, series_ids: list[str], **extra: Any) -> dict[str, Any]:
    group = {
        "id": group_id,
        "name": name,
        "layout": extra.pop("layout", "overlay"),
        "chart": extra.pop("chart", "line"),
        "charts": extra.pop("charts", list(_LINE)),
        "indexable": bool(extra.pop("indexable", False)),
        "series": [_public_series(_SPECS[series_id]) for series_id in series_ids],
    }
    note = extra.pop("note", "")
    if note:
        group["note"] = note
    return group


def browser_catalog() -> dict[str, Any]:
    macro_groups = [
        ("rates", "利率", "日频。横轴为发布日。", "overlay", "line", _LINE, False),
        ("pmi", "景气", "月频，横轴为发布日。", "overlay", "step", _STEP, False),
        ("inflation", "通胀", "同比、环比已经是水平，不再做差分。横轴为发布日。", "overlay", "step", _STEP, False),
        ("money_pct", "货币信用", "同比口径。横轴为发布日。", "overlay", "step", _STEP, False),
        ("money_level", "社融与贷款", "单位亿元，与同比序列分开。横轴为发布日。", "overlay", "bar", ["bar", "step", "line"], False),
        ("activity", "增长", "月频同比。横轴为发布日。", "overlay", "step", _STEP, False),
        ("gdp", "GDP", "季频。横轴为发布日。", "overlay", "step", _STEP, False),
    ]
    macro = []
    for group_id, name, note, layout, chart, charts, indexable in macro_groups:
        ids = [f"macro.{code}" for code, _n, _u, _f, grp in _MACRO if grp == group_id]
        macro.append(_group(
            group_id, name, ids, layout=layout, chart=chart, charts=list(charts),
            indexable=indexable, note=note,
        ))

    cross_groups = [
        ("bond", "聚源债券", ["xa.600020005", "xa.600020009", "xa.spread_5y_1y"],
         "overlay", "line", _LINE, False,
         "收益率同一单位。5年减1年是这两条之差，不是国元数据10年减1年。"),
        ("commodity", "聚源商品", ["xa.1330025173", "xa.1085340045", "xa.1030120001"],
         "small", "line", _LINE, True, "单位不同，默认分图。可指数化后叠在一张图上。"),
        ("fx", "聚源外汇", ["xa.110253785"],
         "overlay", "line", _LINE, False, ""),
        ("lite_yield", "一屏利率", ["lite.cn2y", "lite.us10y"],
         "overlay", "line", _LINE, False, "公开源，不替代聚源中债。"),
        ("lite_fx", "一屏汇率", ["lite.dxy", "lite.usdcny", "lite.usdjpy", "lite.dtwexbgs"],
         "small", "line", _LINE, True, "单位不同，默认分图。"),
        ("lite_cmd", "一屏商品", ["lite.gc", "lite.cad", "lite.cl"],
         "small", "line", _LINE, True, "公开源商品，与聚源序列并列。"),
        ("lite_equity", "一屏沪深300", ["lite.hs300"],
         "overlay", "line", _LINE, False, "公开源，不替代 000300.SH。"),
    ]
    cross = []
    for group_id, name, ids, layout, chart, charts, indexable, note in cross_groups:
        cross.append(_group(
            group_id, name, ids, layout=layout, chart=chart, charts=list(charts),
            indexable=indexable, note=note,
        ))

    return {
        "categories": [
            {
                "id": "equity",
                "name": "股票与指数",
                "mode": "bars",
                "note": "正式代码的去重日线。一次最多四条。公开源与国元数据序列在其他分类，不并进这张图。",
                "source": "dwd.bar_daily",
                "charts": ["line", "area", "bar", "candle"],
                "chart": "line",
                "indexable": True,
                "anchors": [
                    {"symbol": "000300.SH", "name": "沪深300"},
                    {"symbol": "000001.SH", "name": "上证指数"},
                    {"symbol": "399001.SZ", "name": "深证成指"},
                    {"symbol": "399006.SZ", "name": "创业板指"},
                ],
            },
            {
                "id": "breadth",
                "name": "市场宽度",
                "mode": "preset",
                "note": "每个交易日一行，由个股行情汇总。",
                "source": "ods.market_breadth",
                "groups": [
                    _group(
                        "count", "涨跌家数",
                        ["breadth.n_advancers", "breadth.n_decliners", "breadth.n_unchanged"],
                        layout="overlay", chart="stack",
                        charts=["stack", "line", "bar"],
                        note="涨红、跌绿、平盘中性色。",
                    ),
                    _group(
                        "limit", "涨跌停",
                        ["breadth.n_limit_up", "breadth.n_limit_down"],
                        layout="overlay", chart="bar", charts=["bar", "line"],
                    ),
                    _group(
                        "ma", "站上均线",
                        ["breadth.pct_above_ma20", "breadth.pct_above_ma60"],
                        layout="overlay", chart="area", charts=["area", "line"],
                    ),
                    _group(
                        "ret", "收益",
                        ["breadth.median_ret_1d", "breadth.mean_ret_1d"],
                        layout="overlay", chart="line", charts=list(_LINE),
                    ),
                    _group(
                        "amount", "成交额",
                        ["breadth.amount_total"],
                        layout="overlay", chart="bar", charts=["bar", "line", "area"],
                    ),
                ],
            },
            {
                "id": "macro",
                "name": "宏观",
                "mode": "preset",
                "note": "十五个已采集指标。横轴是发布日。",
                "source": "dwd.macro_indicator",
                "groups": macro,
            },
            {
                "id": "cross",
                "name": "债券商品外汇",
                "mode": "preset",
                "note": "聚源序列与一屏公开序列分列。商品和汇率单位不同，默认分图。",
                "source": "dwd.bar_daily",
                "groups": cross,
            },
            {
                "id": "valuation",
                "name": "估值",
                "mode": "preset",
                "note": "沪深300 公开估值，代码 SH000300。",
                "source": "ods_index_valuation_daily",
                "groups": [
                    _group("pe", "市盈率", ["val.pe"], chart="line", charts=list(_LINE)),
                    _group("pb", "市净率", ["val.pb"], chart="line", charts=list(_LINE)),
                    _group(
                        "percentile", "分位",
                        ["val.pe_percentile", "val.pb_percentile"],
                        chart="area", charts=["area", "line"],
                        note="0 到 100。",
                    ),
                ],
            },
            {
                "id": "flow",
                "name": "资金流",
                "mode": "flow",
                "note": "只覆盖已入库的约一百五十只股票、约两个月，不是全市场。图为超大、大、中、小单净额。",
                "source": "ods_fund_flow_daily",
                "chart": "stack",
                "charts": ["stack", "line", "bar"],
            },
            {
                "id": "gyzq",
                "name": "国元数据序列",
                "mode": "preset",
                "note": "国元数据清洗后的价格、收益率和派生序列。与 000300.SH、LITE:HS300 不是同一条线。",
                "source": "dwd.gyzq_asset_daily",
                "groups": [
                    _group(
                        "close", "价格",
                        [f"gyzq.close.{slug}" for slug, _n, _a in _GYZQ_CLOSE],
                        layout="small", chart="line", charts=list(_LINE), indexable=True,
                        note="单位不同，默认分图。",
                    ),
                    _group(
                        "yield", "收益率",
                        [f"gyzq.yield.{slug}" for slug, _n, _a in _GYZQ_YIELD],
                        layout="overlay", chart="line", charts=list(_LINE),
                        note="美国10年只作参考，不与中国曲线混成一条腿。",
                    ),
                    _group(
                        "curve", "期限利差",
                        ["gyzq.curve"],
                        chart="area", charts=["area", "line", "bar"],
                    ),
                    _group(
                        "turnover", "期货成交额",
                        ["gyzq.turnover"],
                        chart="line", charts=list(_LINE),
                    ),
                    _group(
                        "liquidity", "流动性",
                        ["gyzq.liquidity"],
                        chart="line", charts=list(_LINE),
                    ),
                    _group(
                        "surprise", "宏观意外",
                        ["gyzq.surprise"],
                        chart="bar", charts=["bar", "line"],
                    ),
                ],
            },
        ],
        "unavailable": [
            {
                "name": "北向资金",
                "reason": "通道日表按设计为空，没有日频读数，不占主图。",
            },
        ],
    }
