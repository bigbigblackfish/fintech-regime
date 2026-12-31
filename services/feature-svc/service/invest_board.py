"""投资看板。只使用库内已有序列，对照资产管理视角的五块指标。

缺序列的指标放进 missing，不估算、不补造。
"""
from __future__ import annotations

from datetime import date, datetime

import numpy as np

from service.asset_states import (
    BRENT,
    COPPER,
    FX,
    GOLD,
    _fmt,
    _load_bars,
    _num,
    _parse_day,
    _sql_in,
    _ymd,
    change_over,
    percentile_of,
)

PMI = "110166523"
IP = "110000255"
SF_STOCK = "150006354"
M1 = "110111409"
M2 = "110111411"
CPI = "110255493"
PPI = "110251401"
SHIBOR = "601280005"
CGB_10Y = "600020013"

HS300 = "000300.SH"
CSI500 = "000905.SH"
CSI1000 = "000852.SH"
CHINEXT = "399006.SZ"
SSE50 = "000016.SH"
DIVIDEND = "000922.CSI"  # 中证红利（中证编制代码用 .CSI；2026-10-12 后缀迁移后旧 .SH 取不到数）
CGB_1Y = "JY:600020005"
CGB_5Y = "JY:600020009"


def merrill_quadrant(growth_up: bool, inflation_up: bool) -> tuple[str, str]:
    """增长、通胀相对上一期的方向。四象限沿用美林时钟的资产倾向。"""
    if growth_up and not inflation_up:
        return "复苏", "时钟惯例偏向股票"
    if growth_up and inflation_up:
        return "过热", "时钟惯例偏向商品"
    if (not growth_up) and inflation_up:
        return "滞胀", "时钟惯例偏向现金"
    return "衰退", "时钟惯例偏向债券"


def _item(name: str, value: str, note: str) -> dict:
    return {"name": name, "value": value, "note": note}


def _signal(name: str, value: str, detail: str, status: str = "OK", figures=None) -> dict:
    row = {"name": name, "value": value, "detail": detail, "status": status}
    if figures:
        row["figures"] = figures
    return row


def _load_macro_codes(query, codes: list[str], today: date) -> dict:
    rows = query(
        "SELECT indicator_code, toString(period_end), toString(release_date), value "
        "FROM ods.macro_indicator FINAL "
        f"WHERE indicator_code IN ({_sql_in(codes)}) "
        "ORDER BY indicator_code, period_end"
    )
    grouped = {code: [] for code in codes}
    for code, period_end, release_date, value in rows:
        number = _num(value)
        released = _parse_day(release_date)
        if str(code) not in grouped or number is None or released is None or released > today:
            continue
        grouped[str(code)].append((_ymd(period_end), _ymd(release_date), float(number)))
    for code in grouped:
        grouped[code].sort(key=lambda row: row[0])
    return grouped


def _pct(change) -> str:
    if change is None:
        return "—"
    return f"{change * 100:+.2f}%"


def _levels(series):
    return [row[1] for row in series]


def _ret20(series) -> str:
    if len(series) < 21:
        return "—"
    return _pct(change_over(_levels(series), 20))


def _clock(macro: dict) -> dict:
    pmi = macro.get(PMI) or []
    cpi = macro.get(CPI) or []
    if len(pmi) < 2 or len(cpi) < 2:
        return _signal("美林时钟", "样本不足", "制造业 PMI 或 CPI 不足两期，四象限留空。", "NO_DATA")
    growth_delta = pmi[-1][2] - pmi[-2][2]
    infl_delta = cpi[-1][2] - cpi[-2][2]
    if growth_delta == 0 or infl_delta == 0:
        return _signal(
            "美林时钟", "方向持平",
            f"PMI 变动 {_fmt(growth_delta)}，CPI 同比变动 {_fmt(infl_delta)}。有一项持平，不套四象限。",
        )
    name, tilt = merrill_quadrant(growth_delta > 0, infl_delta > 0)
    return _signal(
        "美林时钟", name,
        f"PMI 从 {_fmt(pmi[-2][2])} 到 {_fmt(pmi[-1][2])}，"
        f"CPI 同比从 {_fmt(cpi[-2][2])} 到 {_fmt(cpi[-1][2])}。"
        f"{tilt}。这是周期位置，不是市场特征页的牛熊标签。",
        figures=[{
            "kind": "quadrant",
            "title": "美林时钟",
            "cell": name,
            "caption": "上排增长走高，下排增长走低。左列通胀走低，右列通胀走高",
        }],
    )


def _ratio_signal(name: str, dates, ratios, high_word: str, low_word: str) -> dict:
    if len(ratios) < 60:
        return _signal(name, "样本不足", "共同日期不足 60 个，分位留空。", "NO_DATA")
    pct = percentile_of(ratios, ratios[-1])
    if pct is None:
        return _signal(name, "—", "分位没有算出。", "NO_DATA")
    if pct >= 60:
        state = high_word
    elif pct <= 40:
        state = low_word
    else:
        state = "中性"
    return _signal(
        name, state,
        f"比值 {_fmt(ratios[-1], 4)}，历史分位 {_fmt(pct, 1)}，日期 {dates[-1]}。",
        figures=[
            {
                "kind": "line",
                "title": name,
                "points": [round(float(v), 4) for v in ratios[-60:]],
                "caption": f"最新 {dates[-1]}",
            },
            {
                "kind": "meter",
                "title": "历史分位",
                "value": round(float(pct), 1),
                "min": 0,
                "max": 100,
                "mark": 60,
                "caption": "琥珀线是 60。不高于 40 走另一侧",
            },
        ],
    )


def _align_ratio(left, right):
    right_map = {day: value for day, value in right}
    dates, ratios = [], []
    for day, value in left:
        base = right_map.get(day)
        if base not in (None, 0):
            dates.append(day)
            ratios.append(value / base)
    return dates, ratios


def _stock_bond_corr(index_series, yield_series) -> dict:
    ymap = {day: value for day, value in yield_series}
    days, prices, yields = [], [], []
    for day, price in index_series:
        if day in ymap and price > 0:
            days.append(day)
            prices.append(price)
            yields.append(ymap[day])
    if len(prices) < 61:
        return _signal("股债相关性", "样本不足", "沪深300与10年国债的共同日期不足。", "NO_DATA")
    ret = np.diff(np.log(np.asarray(prices, dtype=float)))
    dy = np.diff(np.asarray(yields, dtype=float))
    window = 60
    if ret.size < window:
        return _signal("股债相关性", "样本不足", "收益样本短于 60 日。", "NO_DATA")
    coef = float(np.corrcoef(ret[-window:], dy[-window:])[0, 1])
    if not np.isfinite(coef):
        return _signal("股债相关性", "—", "相关系数没有算出。", "NO_DATA")
    if coef >= 0.2:
        state = "转正"
    elif coef <= -0.2:
        state = "为负"
    else:
        state = "近零"
    return _signal(
        "股债相关性", state,
        f"沪深300日收益与10年国债收益率变动的60日相关 {coef:.2f}，截止 {days[-1]}。"
        "转正表示这段时间股债同向更多。",
        figures=[{
            "kind": "meter",
            "title": "60日相关",
            "value": round(coef, 2),
            "min": -1,
            "max": 1,
            "mark": 0.2,
            "caption": "琥珀线是 0.2。不高于 -0.2 记为负，中间记近零",
        }],
    )


def _macro_items(macro: dict) -> tuple[list[dict], list[dict]]:
    items = []
    figures = []
    bars = []
    pmi = macro.get(PMI) or []
    if pmi:
        side = "50 上方" if pmi[-1][2] >= 50 else "50 下方"
        items.append(_item(
            "制造业PMI", _fmt(pmi[-1][2]),
            f"统计期 {pmi[-1][0]}，处在 {side}",
        ))
        figures.append({
            "kind": "meter",
            "title": "制造业PMI",
            "value": round(float(pmi[-1][2]), 2),
            "min": 45,
            "max": 55,
            "mark": 50,
            "caption": "琥珀线是 50",
        })
    ip = macro.get(IP) or []
    if ip:
        items.append(_item("工业增加值同比", _fmt(ip[-1][2]), f"统计期 {ip[-1][0]}，单位 %"))
        bars.append({"name": "工业增加值", "value": round(float(ip[-1][2]), 2)})
    sf = macro.get(SF_STOCK) or []
    if sf:
        items.append(_item("社融存量同比", _fmt(sf[-1][2]), f"统计期 {sf[-1][0]}，单位 %"))
        bars.append({"name": "社融存量", "value": round(float(sf[-1][2]), 2)})
    m1 = {row[0][:7]: row[2] for row in (macro.get(M1) or [])}
    m2 = {row[0][:7]: row[2] for row in (macro.get(M2) or [])}
    months = sorted(set(m1) & set(m2))
    if months:
        gap = m1[months[-1]] - m2[months[-1]]
        move = ""
        if len(months) >= 2:
            prev = m1[months[-2]] - m2[months[-2]]
            move = "，较上一期走阔" if gap > prev else "，较上一期收窄"
        items.append(_item(
            "M1−M2", _fmt(gap),
            f"{months[-1]}，M1 同比减 M2 同比{move}",
        ))
        bars.append({"name": "M1−M2", "value": round(float(gap), 2)})
    cpi = macro.get(CPI) or []
    if cpi:
        items.append(_item("CPI同比", _fmt(cpi[-1][2]), f"统计期 {cpi[-1][0]}，单位 %"))
        bars.append({"name": "CPI", "value": round(float(cpi[-1][2]), 2)})
    ppi = macro.get(PPI) or []
    if ppi:
        items.append(_item("PPI同比", _fmt(ppi[-1][2]), f"统计期 {ppi[-1][0]}，单位 %"))
        bars.append({"name": "PPI", "value": round(float(ppi[-1][2]), 2)})
    shibor = macro.get(SHIBOR) or []
    if shibor:
        note = f"统计期 {shibor[-1][0]}"
        if len(shibor) >= 4:
            note += f"，近 3 期变动 {_fmt(shibor[-1][2] - shibor[-4][2])} 个百分点"
        items.append(_item("SHIBOR 3个月", _fmt(shibor[-1][2]), note))
    if bars:
        figures.append({
            "kind": "bars",
            "title": "同比与剪刀差",
            "unit": "%",
            "bars": bars,
            "caption": "PMI 和 SHIBOR 单位不同，不放进这组柱",
        })
    return items, figures


def _bond_items(bars, macro: dict) -> tuple[list[dict], list[dict]]:
    items = []
    figures = []
    y10 = macro.get(CGB_10Y) or []
    y1 = bars.get(CGB_1Y) or []
    y5 = bars.get(CGB_5Y) or []
    if y10:
        items.append(_item("10年国债收益率", _fmt(y10[-1][2], 4), f"日期 {y10[-1][0]}，单位是收益率百分数"))
    if y1:
        items.append(_item("1年国债收益率", _fmt(y1[-1][1], 4), f"日期 {y1[-1][0]}"))
    if y5:
        items.append(_item("5年国债收益率", _fmt(y5[-1][1], 4), f"日期 {y5[-1][0]}"))
    if y1 and y5:
        map1 = {day: value for day, value in y1}
        spreads = [(day, value - map1[day]) for day, value in y5 if day in map1]
        if spreads:
            pct = percentile_of([row[1] for row in spreads], spreads[-1][1])
            items.append(_item(
                "5年−1年利差", _fmt(spreads[-1][1], 4),
                f"日期 {spreads[-1][0]}，历史分位 {_fmt(pct, 1)}。库内没有 2 年与 30 年，这里不用 10年−2年",
            ))
    if y10 and y1:
        map1 = {day: value for day, value in y1}
        matched = [(day, value - map1[day]) for day, _, value in y10 if day in map1]
        if matched:
            items.append(_item(
                "10年−1年利差", _fmt(matched[-1][1], 4),
                f"日期 {matched[-1][0]}。这是已有期限的利差，不是 10年−2年",
            ))
    curve = []
    if y1:
        curve.append({"name": "1年", "value": round(float(y1[-1][1]), 4)})
    if y5:
        curve.append({"name": "5年", "value": round(float(y5[-1][1]), 4)})
    if y10:
        curve.append({"name": "10年", "value": round(float(y10[-1][2]), 4)})
    if len(curve) >= 2:
        figures.append({
            "kind": "curve",
            "title": "国债收益率",
            "points": curve,
            "caption": "收盘列是收益率百分数。库内没有 2 年和 30 年",
        })
    return items, figures


def _equity_items(bars) -> tuple[list[dict], list[dict]]:
    items = []
    figures = []
    ret_bars = []
    for symbol, name in (
        (HS300, "沪深300"), (CSI500, "中证500"), (CSI1000, "中证1000"), (CHINEXT, "创业板指"),
    ):
        series = bars.get(symbol) or []
        if not series:
            continue
        change = change_over(_levels(series), 20) if len(series) >= 21 else None
        items.append(_item(
            name, _pct(change) if change is not None else "—",
            f"近 20 个观测涨跌，收盘 {_fmt(series[-1][1], 2)}，日期 {series[-1][0]}",
        ))
        if change is not None:
            ret_bars.append({"name": name, "value": round(change * 100, 2)})
    large = bars.get(SSE50) or []
    small = bars.get(CSI1000) or []
    if large and small:
        dates, ratios = _align_ratio(large, small)
        if len(ratios) >= 60:
            pct = percentile_of(ratios, ratios[-1])
            state = "大盘相对偏强" if pct is not None and pct >= 60 else (
                "小盘相对偏强" if pct is not None and pct <= 40 else "大小盘接近"
            )
            items.append(_item(
                "上证50 / 中证1000", _fmt(ratios[-1], 4),
                f"{state}，比值历史分位 {_fmt(pct, 1)}，日期 {dates[-1]}",
            ))
            if pct is not None:
                figures.append({
                    "kind": "meter",
                    "title": "上证50 / 中证1000 历史分位",
                    "value": round(float(pct), 1),
                    "min": 0,
                    "max": 100,
                    "mark": 60,
                    "caption": "不低于 60 记大盘相对偏强，不高于 40 记小盘相对偏强",
                })
    div = bars.get(DIVIDEND) or []
    hs = bars.get(HS300) or []
    if len(div) >= 21 and len(hs) >= 21:
        extra = change_over(_levels(div), 20)
        base = change_over(_levels(hs), 20)
        if extra is not None and base is not None:
            items.append(_item(
                "中证红利相对沪深300", _pct(extra - base),
                f"近 20 个观测超额。红利自身 {_pct(extra)}，沪深300 {_pct(base)}",
            ))
            ret_bars.append({"name": "红利超额", "value": round((extra - base) * 100, 2)})
    if ret_bars:
        figures.append({
            "kind": "bars",
            "title": "近20个观测涨跌",
            "unit": "%",
            "bars": ret_bars,
        })
    return items, figures


def _fx_items(bars) -> tuple[list[dict], list[dict]]:
    series = bars.get(FX) or []
    if len(series) < 21:
        return [], []
    return [_item(
        "美元兑人民币中间价", _fmt(series[-1][1], 4),
        f"日期 {series[-1][0]}，近 20 个观测 {_ret20(series)}",
    )], [{
        "kind": "line",
        "title": "中间价",
        "points": [round(float(v), 4) for v in _levels(series)[-60:]],
        "caption": f"近 20 个观测 {_ret20(series)}",
    }]


def _commodity_items(bars) -> tuple[list[dict], list[dict]]:
    items = []
    ret_bars = []
    for symbol, name, digits in (
        (GOLD, "伦敦金", 2), (BRENT, "布伦特", 2), (COPPER, "LME铜", 2),
    ):
        series = bars.get(symbol) or []
        if not series:
            continue
        change = change_over(_levels(series), 20) if len(series) >= 21 else None
        items.append(_item(
            name, _pct(change) if change is not None else "—",
            f"近 20 个观测涨跌，最新 {_fmt(series[-1][1], digits)}，日期 {series[-1][0]}",
        ))
        if change is not None:
            ret_bars.append({"name": name, "value": round(change * 100, 2)})
    figures = []
    if ret_bars:
        figures.append({"kind": "bars", "title": "近20个观测涨跌", "unit": "%", "bars": ret_bars})
    return items, figures


def _missing() -> list[dict]:
    rows = [
        ("宏观", "美国非农、失业率、花旗美国经济意外指数", "库内没有海外增长序列"),
        ("宏观", "核心CPI、美国CPI、核心PCE", "库内只有中国 CPI 与 PPI 同比"),
        ("宏观", "DR007、社融脉冲", "库内流动性锚是 SHIBOR 3个月，没有 DR007，也没有现成的社融脉冲"),
        ("债券", "10年−2年、30年−10年", "库内国债曲线是 1 年、5 年、10 年"),
        ("债券", "国开债−国债、信用利差", "没有国开债和产业债收益率"),
        ("债券", "美债10年/2年、MOVE、中美10年利差", "没有美债收益率和债市波动率指数"),
        ("股票", "恒生指数、标普500、纳指", "指数库是境内宽基与申万行业"),
        ("股票", "沪深300市盈率、市净率及分位", "没有估值序列，股权风险溢价因此也留空"),
        ("股票", "两市成交额、换手率、两融余额、新发基金", "没有全市场成交与资金流序列"),
        ("股票", "VIX、50ETF隐含波动率", "没有期权与海外波动率"),
        ("股票", "成长/价值比值", "没有成长指数和价值指数"),
        ("汇率", "美元指数、离岸人民币、CFETS、美元兑日元、欧元兑美元", "汇率只入库了美元兑人民币中间价"),
        ("信号", "股权风险溢价", "需要沪深300盈利收益率，估值序列未入库"),
        ("信号", "信用利差与VIX联合预警", "两条序列都未入库"),
        ("信号", "北向资金", "没有外资流向序列"),
    ]
    return [{"module": module, "name": name, "reason": reason} for module, name, reason in rows]


def assemble_invest_board(query, today: date | None = None) -> dict:
    today = today or datetime.now().date()
    codes = [PMI, IP, SF_STOCK, M1, M2, CPI, PPI, SHIBOR, CGB_10Y]
    macro = _load_macro_codes(query, codes, today)
    symbols = [HS300, CSI500, CSI1000, CHINEXT, SSE50, DIVIDEND, CGB_1Y, CGB_5Y, FX, GOLD, BRENT, COPPER]
    bars = _load_bars(query, symbols)
    y10 = [(row[0], row[2]) for row in (macro.get(CGB_10Y) or [])]
    copper_gold_dates, copper_gold = _align_ratio(bars.get(COPPER) or [], bars.get(GOLD) or [])
    gold_oil_dates, gold_oil = _align_ratio(bars.get(GOLD) or [], bars.get(BRENT) or [])
    macro_items, macro_figs = _macro_items(macro)
    equity_items, equity_figs = _equity_items(bars)
    bond_items, bond_figs = _bond_items(bars, macro)
    fx_items, fx_figs = _fx_items(bars)
    commodity_items, commodity_figs = _commodity_items(bars)
    return {
        "status": "OK",
        "as_of": today.isoformat(),
        "refresh": "打开本页时读取库内最新值。日频和月频沿用现有入库，本页不另建刷新任务。",
        "signals": [
            _clock(macro),
            _ratio_signal("铜金比", copper_gold_dates, copper_gold, "增长预期偏强", "避险相对占优"),
            _ratio_signal("金油比", gold_oil_dates, gold_oil, "黄金相对原油偏强", "黄金相对原油偏弱"),
            _stock_bond_corr(bars.get(HS300) or [], y10),
        ],
        "modules": [
            {"id": "macro", "title": "宏观", "items": macro_items, "figures": macro_figs},
            {"id": "equity", "title": "股票", "items": equity_items, "figures": equity_figs},
            {"id": "bond", "title": "债券", "items": bond_items, "figures": bond_figs},
            {"id": "fx", "title": "汇率", "items": fx_items, "figures": fx_figs},
            {"id": "commodity", "title": "商品", "items": commodity_items, "figures": commodity_figs},
        ],
        "missing": _missing(),
    }
