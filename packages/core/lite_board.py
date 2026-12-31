"""一屏看板组装。只消费已入库序列，缺数写「尚未入库」，不估算。

利差、铜金比只在同日交点上计算。ERP 用的中债 10 年不晚于估值日。
"""
from __future__ import annotations

from datetime import date

ORDER = ("equity", "fx", "bond", "macro", "commodity", "erp")
CHART_N = 120
RATIO_LOOKBACK = 60
FX_LOOKBACK = 20
EMPTY = "—"

PMI_CODE = "110166523"
CPI_CODE = "110255493"
PPI_CODE = "110251401"
CGB_10Y = "600020013"

REFRESH = (
    "公开序列每日 08:10 增量外盘与 FRED，18:20 增量境内收盘、快照与估值。"
    "本页只读已入库数据。"
)


def _num(value) -> float | None:
    if value is None or value == "":
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if num != num:
        return None
    return num


def _day(value) -> str:
    return str(value or "")[:10]


def series_of(rows) -> list[dict]:
    """按日期去重，同日以后出现的值为准。"""
    found: dict[str, float] = {}
    for row in rows or []:
        day = _day(row.get("d"))
        close = _num(row.get("c"))
        if len(day) != 10 or close is None:
            continue
        found[day] = close
    return [{"d": day, "c": found[day]} for day in sorted(found)]


def merge_prefer_official(official, lite) -> tuple[list[dict], str]:
    """正式序列优先；同一天已有正式收盘时不用 LITE。返回序列与最新点来源。"""
    left = series_of(official)
    right = series_of(lite)
    by = {row["d"]: row["c"] for row in right}
    official_days = set()
    for row in left:
        by[row["d"]] = row["c"]
        official_days.add(row["d"])
    merged = [{"d": day, "c": by[day]} for day in sorted(by)]
    if not merged:
        return [], ""
    origin = "official" if merged[-1]["d"] in official_days else "lite"
    return merged, origin


def align_same_day(left, right) -> list[dict]:
    left_map = {row["d"]: row["c"] for row in series_of(left)}
    out = []
    for row in series_of(right):
        if row["d"] in left_map:
            out.append({"d": row["d"], "left": left_map[row["d"]], "right": row["c"]})
    return out


def latest_on_or_before(rows, day: str) -> dict | None:
    found = None
    for row in series_of(rows):
        if row["d"] <= day:
            found = row
    return found


def _tail(rows: list[dict], n: int = CHART_N) -> list[dict]:
    return rows[-n:] if len(rows) > n else list(rows)


def _fmt(value: float | None, digits: int = 2) -> str:
    if value is None:
        return EMPTY
    return f"{value:.{digits}f}"


def _pct(last: float, prev: float) -> float | None:
    if prev == 0:
        return None
    return (last / prev - 1.0) * 100.0


def _pct_text(value: float | None) -> str | None:
    if value is None:
        return None
    return f"{value:+.2f}%"


def _tone(value: float | None) -> str:
    if value is None or value == 0:
        return ""
    return "up" if value > 0 else "down"


def _chip(text: str | None, tone: str = "") -> dict | None:
    if not text:
        return None
    return {"text": text, "tone": tone}


def _line(title: str, rows: list[dict], *, guide: float | None = None, guide_label: str = "") -> dict | None:
    window = _tail(rows)
    if len(window) < 2:
        return None
    return {
        "kind": "line",
        "title": title,
        "points": [row["c"] for row in window],
        "dates": [row["d"] for row in window],
        "guide": guide,
        "guide_label": guide_label,
    }


def _module(mid: str, title: str, big: str, detail: str, *, unit: str = "", tone: str = "",
            chips: list | None = None, figure: dict | None = None) -> dict:
    return {
        "id": mid,
        "title": title,
        "big": big,
        "unit": unit,
        "tone": tone,
        "chips": [chip for chip in (chips or []) if chip],
        "figures": [figure] if figure else [],
        "detail": detail,
    }


def _released(rows, today: date) -> list[dict]:
    out = []
    today_s = today.isoformat()
    for row in rows or []:
        release = _day(row.get("release"))
        value = _num(row.get("v"))
        day = _day(row.get("d"))
        if len(day) != 10 or value is None or len(release) != 10 or release > today_s:
            continue
        out.append({"d": day, "c": value, "release": release})
    out.sort(key=lambda row: row["d"])
    return out


def _lookback_delta(rows: list[dict], n: int) -> float | None:
    if len(rows) <= n:
        return None
    return rows[-1]["c"] - rows[-1 - n]["c"]


def _bp(spread: float) -> str:
    bp = spread * 100.0
    if abs(bp) >= 10:
        return f"{bp:+.0f}bp"
    return f"{bp:+.1f}bp"


def _pe_pct_text(value) -> str | None:
    num = _num(value)
    if num is None:
        return None
    shown = num * 100.0 if num <= 1.5 else num
    return f"PE分位 {shown:.0f}%"


def _equity(bundle) -> dict:
    merged, origin = merge_prefer_official(bundle.get("hs300_official"), bundle.get("hs300_lite"))
    pe = bundle.get("pe") or {}
    pe_value = _num(pe.get("pe"))
    if not merged:
        return _module(
            "equity", "股票 · 沪深300", EMPTY,
            "沪深300尚未入库。",
        )
    last = merged[-1]
    change = _pct(last["c"], merged[-2]["c"]) if len(merged) > 1 else None
    chips = [
        _chip(_pct_text(change), _tone(change)),
        _chip(f"PE {_fmt(pe_value)}" if pe_value else "PE尚未入库"),
        _chip(_pe_pct_text(pe.get("pe_percentile"))),
    ]
    if origin == "official":
        source = "最新收盘来自正式代码。"
    else:
        source = "正式代码无该日，最新收盘由公开序列补上。"
    ey = f"盈利收益率 {_fmt(100.0 / pe_value)}%。" if pe_value else "市盈率尚未入库。"
    detail = f"收盘 {_fmt(last['c'])}（{last['d']}），较前一交易日 {_pct_text(change) or EMPTY}。{ey}{source}"
    return _module(
        "equity", "股票 · 沪深300", _fmt(last["c"]), detail,
        tone=_tone(change), chips=chips, figure=_line("沪深300", merged),
    )


def _fx(bundle) -> dict:
    rows = series_of(bundle.get("dtwexbgs"))
    snaps = [
        ("DXY", bundle.get("dxy")),
        ("USDCNY", bundle.get("usdcny")),
        ("USDJPY", bundle.get("usdjpy")),
    ]
    chips = []
    for name, snap in snaps:
        close = _num((snap or {}).get("c"))
        label = f"{name} {_fmt(close)}" if close is not None else f"{name}尚未入库"
        chips.append(_chip(label))
    if not rows:
        return _module("fx", "汇率 · 广义美元", EMPTY, "广义美元指数尚未入库。", chips=chips)
    last = rows[-1]
    delta = _lookback_delta(rows, FX_LOOKBACK)
    if delta is None:
        move = "样本不足 20 个观测，方向留空。"
    elif delta > 0:
        move = f"近 {FX_LOOKBACK} 个观测上升 {_fmt(delta)}。"
    elif delta < 0:
        move = f"近 {FX_LOOKBACK} 个观测下降 {_fmt(abs(delta))}。"
    else:
        move = f"近 {FX_LOOKBACK} 个观测持平。"
    detail = f"广义美元 {_fmt(last['c'])}（{last['d']}）。{move}现货美元指数与即期汇率为采集日快照。"
    return _module(
        "fx", "汇率 · 广义美元", _fmt(last["c"]), detail,
        tone=_tone(delta), chips=chips, figure=_line("广义美元", rows),
    )


def _bond(bundle) -> dict:
    cn10 = series_of(bundle.get("cn10y"))
    cn_spread = align_same_day(bundle.get("cn10y"), bundle.get("cn2y"))
    us_spread = align_same_day(bundle.get("cn10y"), bundle.get("us10y"))
    chips = []
    if cn_spread:
        spread = cn_spread[-1]["left"] - cn_spread[-1]["right"]
        chips.append(_chip(f"10Y−2Y {_bp(spread)}", _tone(spread)))
    else:
        chips.append(_chip("2Y尚未与10Y对齐"))
    if us_spread:
        spread = us_spread[-1]["left"] - us_spread[-1]["right"]
        chips.append(_chip(f"中美10Y {_bp(spread)}", _tone(spread)))
    else:
        chips.append(_chip("美债尚未与10Y对齐"))
    if not cn10:
        return _module("bond", "债券 · 中国10年国债", EMPTY, "中国10年国债尚未入库。", chips=chips)
    last = cn10[-1]
    prev = cn10[-2]["c"] if len(cn10) > 1 else None
    change = None if prev is None else (last["c"] - prev) * 100.0
    chips.insert(0, _chip(_bp(change / 100.0) if change is not None else None, _tone(change)))
    detail = (
        f"中债10年 {_fmt(last['c'])}%（{last['d']}）。"
        "期限利差与中美利差都取两边同日最近交点。"
    )
    return _module(
        "bond", "债券 · 中国10年国债", _fmt(last["c"]), detail,
        unit="%", tone=_tone(change), chips=chips, figure=_line("中国10Y", cn10),
    )


def _macro(bundle, today: date) -> dict:
    pmi = _released(bundle.get("pmi"), today)
    cpi = _released(bundle.get("cpi"), today)
    ppi = _released(bundle.get("ppi"), today)
    chips = [
        _chip(f"CPI {_fmt(cpi[-1]['c'], 1)}%" if cpi else "CPI尚未入库"),
        _chip(f"PPI {_fmt(ppi[-1]['c'], 1)}%" if ppi else "PPI尚未入库"),
    ]
    if not pmi:
        return _module("macro", "宏观 · 制造业 PMI", EMPTY, "制造业 PMI 尚未入库。", chips=chips)
    last = pmi[-1]
    vs50 = last["c"] - 50.0
    if len(pmi) > 1:
        step = last["c"] - pmi[-2]["c"]
        step_text = f"较上期 {_fmt(step, 1)}。"
    else:
        step = None
        step_text = "仅有一期，环比留空。"
    if vs50 > 0:
        line50 = "高于荣枯线 50。"
    elif vs50 < 0:
        line50 = "低于荣枯线 50。"
    else:
        line50 = "持平荣枯线 50。"
    detail = f"制造业 PMI {_fmt(last['c'], 1)}（{last['d']}），{line50}{step_text}"
    return _module(
        "macro", "宏观 · 制造业 PMI", _fmt(last["c"], 1), detail,
        tone=_tone(step if step is not None else vs50),
        chips=chips,
        figure=_line("制造业 PMI", pmi, guide=50.0, guide_label="荣枯线"),
    )


def _ratio_rows(copper, gold) -> list[dict]:
    out = []
    for row in align_same_day(copper, gold):
        if row["right"] == 0:
            continue
        out.append({"d": row["d"], "c": row["left"] / row["right"]})
    return out


def _commodity(bundle) -> dict:
    gold = series_of(bundle.get("gc"))
    copper = series_of(bundle.get("cad"))
    oil = series_of(bundle.get("cl"))
    ratios = _ratio_rows(bundle.get("cad"), bundle.get("gc"))
    chips = [
        _chip(f"金 {_fmt(gold[-1]['c'], 1)}" if gold else "黄金尚未入库"),
        _chip(f"铜 {_fmt(copper[-1]['c'], 1)}" if copper else "铜尚未入库"),
        _chip(f"油 {_fmt(oil[-1]['c'], 2)}" if oil else "原油尚未入库"),
    ]
    if not ratios:
        return _module("commodity", "商品 · 铜金比", EMPTY, "铜或黄金尚未入库，铜金比留空。", chips=chips)
    last = ratios[-1]
    delta = _lookback_delta(ratios, RATIO_LOOKBACK)
    if delta is None:
        move = "样本不足约 60 个观测，方向留空。"
        tone = ""
    elif delta > 0:
        move = f"较约 {RATIO_LOOKBACK} 个观测前上升，铜相对黄金走强。"
        tone = "up"
    elif delta < 0:
        move = f"较约 {RATIO_LOOKBACK} 个观测前下降，黄金相对铜走强。"
        tone = "down"
    else:
        move = f"较约 {RATIO_LOOKBACK} 个观测前持平。"
        tone = ""
    detail = f"铜金比 {_fmt(last['c'], 3)}（{last['d']}，同日铜/金）。{move}"
    return _module(
        "commodity", "商品 · 铜金比", _fmt(last["c"], 3), detail,
        tone=tone, chips=chips, figure=_line("铜金比", ratios),
    )


def _erp(bundle) -> dict:
    pe = bundle.get("pe") or {}
    pe_value = _num(pe.get("pe"))
    pe_day = _day(pe.get("trade_date"))
    cn10 = series_of(bundle.get("cn10y"))
    if pe_value is None or len(pe_day) != 10:
        return _module(
            "erp", "信号 · 股债性价比", EMPTY,
            "沪深300市盈率尚未入库，股债性价比留空。",
            figure=_line("中债10Y", cn10) if cn10 else None,
        )
    ey = 100.0 / pe_value
    bond = latest_on_or_before(cn10, pe_day)
    chips = [_chip(f"盈利收益率 {_fmt(ey)}%")]
    if bond is None:
        return _module(
            "erp", "信号 · 股债性价比", EMPTY,
            "不晚于估值日的中债10年尚未入库。",
            chips=chips,
            figure=_line("中债10Y", cn10, guide=ey, guide_label="盈利收益率"),
        )
    erp = ey - bond["c"]
    chips.append(_chip(f"10Y {_fmt(bond['c'])}%"))
    detail = (
        f"盈利收益率 {_fmt(ey)}% − 中债10年 {_fmt(bond['c'])}%（{bond['d']}）"
        f"= {_fmt(erp)}。中债取不晚于估值日 {pe_day} 的最近值。"
    )
    return _module(
        "erp", "信号 · 股债性价比", _fmt(erp), detail,
        unit="pct", tone=_tone(erp), chips=chips,
        figure=_line("中债10Y", cn10, guide=ey, guide_label="盈利收益率"),
    )


def assemble_lite_board(bundle: dict | None, today: date | None = None) -> dict:
    bundle = bundle or {}
    today = today or date.today()
    builders = {
        "equity": lambda: _equity(bundle),
        "fx": lambda: _fx(bundle),
        "bond": lambda: _bond(bundle),
        "macro": lambda: _macro(bundle, today),
        "commodity": lambda: _commodity(bundle),
        "erp": lambda: _erp(bundle),
    }
    modules = [builders[mid]() for mid in ORDER]
    merged, _origin = merge_prefer_official(bundle.get("hs300_official"), bundle.get("hs300_lite"))
    quote_date = merged[-1]["d"] if merged else None
    complete = all(module["big"] != EMPTY for module in modules)
    return {
        "status": "OK" if complete else "PARTIAL",
        "quote_date": quote_date,
        "as_of": today.isoformat(),
        "refresh": REFRESH,
        "modules": modules,
    }
