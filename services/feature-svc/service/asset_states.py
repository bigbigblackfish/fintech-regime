"""五层资产状态。每层用一类可核对的经典算法，并写出决定标签的数字。

宏观用 PMI 阈值，外加四条月频序列标准化后的第一主成分（Stock-Watson 的截面步骤）。
汇率对美元兑人民币的对数变动做两状态高斯马尔可夫切换。
债券用 5 年与 1 年收益率之差的历史分位。
商品用铜金比分位和伦敦金 20 日变动。
股票沿用已落库的隐马尔可夫模型、规则基线、PELT 和宽度，不在这里重训。
"""
from __future__ import annotations

import sys
from datetime import date, datetime
from pathlib import Path

import numpy as np

_HERE = Path(__file__).resolve()
for _candidate in (_HERE.parents[1], _HERE.parents[3] / "packages" if len(_HERE.parents) >= 4 else _HERE.parents[1]):
    if (_candidate / "core").is_dir() and str(_candidate) not in sys.path:
        sys.path.insert(0, str(_candidate))

from core.models.markov import two_state_markov

FX = "JY:110253785"
BOND_1Y = "JY:600020005"
BOND_5Y = "JY:600020009"
GOLD = "JY:1330025173"
BRENT = "JY:1085340045"
COPPER = "JY:1030120001"

PMI = "110166523"
CPI = "110255493"
M2 = "110111411"
SHIBOR = "601280005"
PPI = "110251401"

HMM_VERSION = "hmm-gauss-diag-v2"
PELT_VERSION = "pelt-l2-v1"

_REGIME_CN = {"BULL": "牛市", "BEAR": "熊市", "RANGE": "震荡"}


def _num(value):
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(out):
        return None
    return out


def _ymd(value) -> str:
    text = str(value or "")
    return text[:10]


def _parse_day(text: str) -> date | None:
    try:
        return date.fromisoformat(_ymd(text))
    except ValueError:
        return None


def _sql_in(symbols: list[str]) -> str:
    return ",".join("'" + s.replace("'", "") + "'" for s in symbols)


def percentile_of(history, current) -> float | None:
    arr = np.asarray(list(history), dtype=float)
    arr = arr[np.isfinite(arr)]
    cur = _num(current)
    if arr.size == 0 or cur is None:
        return None
    return float(np.mean(arr <= cur) * 100.0)


def change_over(levels, steps: int = 20) -> float | None:
    arr = np.asarray(list(levels), dtype=float)
    arr = arr[np.isfinite(arr)]
    if arr.size <= steps or arr[-steps - 1] == 0:
        return None
    return float(arr[-1] / arr[-steps - 1] - 1.0)


def diff_over(levels, steps: int = 20) -> float | None:
    arr = np.asarray(list(levels), dtype=float)
    arr = arr[np.isfinite(arr)]
    if arr.size <= steps:
        return None
    return float(arr[-1] - arr[-steps - 1])


def rolling_vol_percentile(levels, window: int = 20):
    arr = np.asarray(list(levels), dtype=float)
    arr = arr[np.isfinite(arr) & (arr > 0)]
    if arr.size < window + 5:
        return None, None
    rets = np.diff(np.log(arr))
    vols = np.array([
        rets[i - window + 1:i + 1].std(ddof=1)
        for i in range(window - 1, rets.size)
    ])
    if vols.size == 0 or not np.isfinite(vols[-1]):
        return None, None
    return float(vols[-1]), percentile_of(vols, vols[-1])


def static_factor(columns: list[list[float]]):
    """列已按同一月份对齐。返回得分、载荷，以及第一主成分解释的方差占比。"""
    mat = np.asarray(columns, dtype=float).T
    if mat.ndim != 2 or mat.shape[0] < 12 or mat.shape[1] < 2:
        return None
    if not np.isfinite(mat).all():
        return None
    center = mat.mean(axis=0)
    scale = mat.std(axis=0, ddof=0)
    if np.any(scale < 1e-12):
        return None
    z = (mat - center) / scale
    _, singular, vt = np.linalg.svd(z, full_matrices=False)
    scores = z @ vt[0]
    loadings = vt[0].copy()
    if loadings[0] < 0:
        scores = -scores
        loadings = -loadings
    explained = float(singular[0] ** 2 / np.sum(singular ** 2))
    return {
        "scores": scores,
        "loadings": loadings,
        "explained": explained,
        "latest": float(scores[-1]),
        "median": float(np.median(scores)),
    }


def _latest_released(rows, today: date):
    chosen = None
    for row in rows:
        released = _parse_day(row[2])
        if released is None or released > today:
            continue
        if chosen is None or row[1] >= chosen[1]:
            chosen = row
    return chosen


def _staleness(release: str, today: date) -> int | None:
    day = _parse_day(release)
    if day is None:
        return None
    return (today - day).days


def _fmt(value, digits=2) -> str:
    num = _num(value)
    if num is None:
        return "—"
    return f"{num:.{digits}f}"


def _points(values, limit=48, digits=4) -> list[float]:
    arr = []
    for value in values:
        num = _num(value)
        if num is not None:
            arr.append(num)
    if len(arr) > limit:
        step = (len(arr) - 1) / (limit - 1)
        picked = [arr[int(round(i * step))] for i in range(limit)]
        picked[-1] = arr[-1]
        arr = picked
    return [round(v, digits) for v in arr]


def _layer(layer_id, title, **fields):
    base = {
        "id": layer_id,
        "title": title,
        "status": "OK",
        "state": "暂无状态",
        "detail": "",
        "model_class": "",
        "algorithm": "",
        "decider_label": "",
        "decider_text": "—",
        "sentence": "",
        "as_of": "",
        "evidence": [],
    }
    base.update(fields)
    return base


def _load_macro(query):
    codes = _sql_in([PMI, CPI, M2, SHIBOR, PPI])
    rows = query(
        "SELECT indicator_code, toString(period_end), toString(release_date), value "
        "FROM ods.macro_indicator FINAL "
        f"WHERE indicator_code IN ({codes}) "
        "ORDER BY indicator_code, period_end"
    )
    grouped = {code: [] for code in (PMI, CPI, M2, SHIBOR, PPI)}
    for code, period_end, release_date, value in rows:
        bucket = grouped.get(str(code))
        if bucket is not None and _num(value) is not None:
            bucket.append((str(code), _ymd(period_end), _ymd(release_date), float(value)))
    return grouped


def build_macro(query, today: date | None = None):
    today = today or date.today()
    grouped = _load_macro(query)
    names = {
        PMI: "制造业PMI",
        CPI: "CPI同比",
        M2: "M2同比",
        SHIBOR: "SHIBOR 3个月",
        PPI: "PPI同比",
    }
    latest = {code: _latest_released(rows, today) for code, rows in grouped.items()}
    evidence = []
    for code in (PMI, CPI, PPI, M2, SHIBOR):
        row = latest.get(code)
        if row is None:
            continue
        stale = _staleness(row[2], today)
        evidence.append({
            "name": names[code],
            "value": _fmt(row[3], 2 if code != SHIBOR else 2),
            "note": f"统计期 {row[1]}，发布日 {row[2]}，陈旧 {stale if stale is not None else '—'} 天",
        })
    pmi = latest.get(PMI)
    cpi = latest.get(CPI)
    ppi = latest.get(PPI)
    if pmi is None:
        return _layer(
            "macro", "宏观", status="NO_DATA",
            model_class="规则，加静态因子",
            algorithm="PMI 相对 50；PMI、CPI、M2、SHIBOR 标准化后的第一主成分对照历史中位数",
            sentence="制造业 PMI 没有已发布的数值，宏观状态留空。",
            evidence=evidence,
        )
    price_high = (
        (cpi is not None and cpi[3] > 2.0)
        or (ppi is not None and ppi[3] > 2.0)
    )
    detail = "价格压力偏高" if price_high else "价格压力不高"
    by_month = {}
    for code in (PMI, CPI, M2, SHIBOR):
        for row in grouped[code]:
            released = _parse_day(row[2])
            if released is None or released > today:
                continue
            by_month.setdefault(row[1][:7], {})[code] = row[3]
    months = sorted(m for m, cols in by_month.items() if len(cols) == 4)
    pmi_hist = []
    for row in grouped.get(PMI) or []:
        released = _parse_day(row[2])
        if released is not None and released <= today:
            pmi_hist.append(row[3])
    pmi_meter = {
        "kind": "meter",
        "title": "制造业PMI",
        "value": round(float(pmi[3]), 2),
        "min": 45,
        "max": 55,
        "mark": 50,
        "caption": "琥珀线是 50",
    }
    factor = None
    if len(months) >= 12:
        columns = [[by_month[m][code] for m in months] for code in (PMI, CPI, M2, SHIBOR)]
        factor = static_factor(columns)
    pmi_side = "50 上方" if pmi[3] >= 50 else "50 下方"
    if factor is None:
        state = "扩张" if pmi[3] >= 50 else "收缩"
        sentence = (
            f"共同月份不足 12 个，周期只看 PMI。制造业 PMI {_fmt(pmi[3])}，处在 {pmi_side}，周期记为{state}。"
            f"{_price_sentence(cpi, ppi, detail)}"
        )
        return _layer(
            "macro", "宏观", state=state, detail=detail,
            model_class="规则",
            algorithm="PMI 相对 50。四指标共同月份不足时不做主成分",
            decider_label="制造业PMI",
            decider_text=_fmt(pmi[3]),
            sentence=sentence,
            as_of=pmi[1],
            evidence=evidence,
            figures=[
                {
                    "kind": "line",
                    "title": "制造业PMI",
                    "points": _points(pmi_hist, 36, 2),
                    "guide": 50,
                    "caption": "虚线是 50",
                },
                pmi_meter,
            ],
        )
    state = "扩张" if factor["latest"] >= factor["median"] else "收缩"
    pmi_state = "扩张" if pmi[3] >= 50 else "收缩"
    disagree = ""
    if pmi_state != state:
        disagree = f"PMI 单独看是{pmi_state}，与因子方向不一致。"
    load_names = ["PMI", "CPI", "M2", "SHIBOR"]
    top = int(np.argmax(np.abs(factor["loadings"])))
    sentence = (
        f"第一主成分 {_fmt(factor['latest'])}，历史中位数 {_fmt(factor['median'])}，"
        f"因子在中位数{'之上' if factor['latest'] >= factor['median'] else '之下'}，周期记为{state}。"
        f"最近共同月份 {months[-1]}。制造业 PMI {_fmt(pmi[3])}，处在 {pmi_side}。{disagree}"
        f"载荷绝对值最大的是 {load_names[top]}（{_fmt(factor['loadings'][top])}），"
        f"第一主成分解释方差 {_fmt(factor['explained'] * 100, 1)}%。"
        f"{_price_sentence(cpi, ppi, detail)}"
    )
    return _layer(
        "macro", "宏观", state=state, detail=detail,
        model_class="规则，加静态因子",
        algorithm="PMI 相对 50；PMI、CPI、M2、SHIBOR 标准化后的第一主成分对照历史中位数",
        decider_label="因子相对中位数",
        decider_text=f"{_fmt(factor['latest'])}（中位数 {_fmt(factor['median'])}）",
        sentence=sentence,
        as_of=months[-1],
        evidence=evidence,
        figures=[
            {
                "kind": "line",
                "title": "第一主成分",
                "points": _points(factor["scores"], 36, 3),
                "guide": round(float(factor["median"]), 3),
                "caption": "虚线是全部共同月份的中位数",
            },
            pmi_meter,
        ],
    )


def _price_sentence(cpi, ppi, detail) -> str:
    cpi_text = f"CPI 同比 {_fmt(cpi[3])}" if cpi else "CPI 暂无已发布值"
    ppi_text = f"PPI 同比 {_fmt(ppi[3])}" if ppi else "PPI 暂无已发布值"
    return f"{cpi_text}，{ppi_text}，{detail}。"


def _load_bars(query, symbols: list[str]):
    rows = query(
        "SELECT symbol, toString(trade_date), close FROM dwd.bar_daily "
        f"WHERE symbol IN ({_sql_in(symbols)}) ORDER BY symbol, trade_date"
    )
    out = {s: [] for s in symbols}
    for symbol, trade_date, close in rows:
        value = _num(close)
        if value is None:
            continue
        out.setdefault(str(symbol), []).append((_ymd(trade_date), value))
    return out


def build_fx(query):
    series = _load_bars(query, [FX]).get(FX) or []
    algo = "对数变动上的两状态高斯马尔可夫切换；后验低于 0.60 记为盘整。20 日波动的历史分位不低于 80 记为波动高"
    if len(series) < 61:
        return _layer(
            "fx", "汇率", status="NO_DATA", model_class="马尔可夫切换", algorithm=algo,
            sentence="美元兑人民币中间价样本不足，汇率状态留空。",
        )
    dates = [row[0] for row in series]
    levels = [row[1] for row in series]
    fitted = two_state_markov(levels)
    chg = change_over(levels, 20)
    _vol, vol_pct = rolling_vol_percentile(levels, 20)
    vol_state = "波动高" if vol_pct is not None and vol_pct >= 80 else "波动低"
    if fitted is None:
        state = "盘整"
        decider = "—"
        fit_text = "两个状态没有分开，趋势记为盘整。"
    else:
        if fitted["post_high"] >= 0.60 and fitted["post_high"] >= fitted["post_low"]:
            state = "贬值"
            decider_p = fitted["post_high"]
        elif fitted["post_low"] >= 0.60:
            state = "升值"
            decider_p = fitted["post_low"]
        else:
            state = "盘整"
            decider_p = max(fitted["post_low"], fitted["post_high"])
        decider = _fmt(decider_p, 4)
        fit_text = (
            f"高均值状态后验 {_fmt(fitted['post_high'], 4)}，低均值状态后验 {_fmt(fitted['post_low'], 4)}，"
            f"趋势记为{state}。高均值对应美元兑人民币上行，也就是人民币贬值。"
        )
        if chg is not None and abs(chg) >= 0.002:
            recent = "贬值" if chg > 0 else "升值"
            if recent != state:
                fit_text += f"近 20 个观测的水平方向是{recent}，与状态不一致，标签仍由后验决定。"
    chg_text = f"{chg * 100:.2f}%" if chg is not None else "—"
    vol_text = f"{vol_pct:.1f}" if vol_pct is not None else "—"
    sentence = (
        f"中间价 {_fmt(levels[-1], 4)}（{dates[-1]}）。{fit_text}"
        f"近 20 个观测变动 {chg_text}。20 日波动历史分位 {vol_text}，{vol_state}。"
    )
    return _layer(
        "fx", "汇率", state=state, detail=vol_state,
        model_class="马尔可夫切换", algorithm=algo,
        decider_label="决定状态的后验",
        decider_text=decider,
        sentence=sentence, as_of=dates[-1],
        evidence=[
            {"name": "美元兑人民币中间价", "value": _fmt(levels[-1], 4), "note": dates[-1]},
            {"name": "20日变动", "value": chg_text, "note": "水平的变化，输入模型的是对数变动"},
            {"name": "20日波动分位", "value": vol_text, "note": "不低于 80 记为波动高"},
        ],
        figures=[
            {
                "kind": "line",
                "title": "中间价",
                "points": _points(levels[-80:], 60, 4),
                "caption": f"近 20 个观测变动 {chg_text}",
            },
            {
                "kind": "meter",
                "title": "20日波动历史分位",
                "value": None if vol_pct is None else round(float(vol_pct), 1),
                "min": 0,
                "max": 100,
                "mark": 80,
                "caption": "琥珀线是 80，不低于这条记为波动高",
            },
        ] + ([] if fitted is None else [{
            "kind": "meter",
            "title": "决定状态的后验",
            "value": round(float(decider_p), 4),
            "min": 0,
            "max": 1,
            "mark": 0.6,
            "caption": "琥珀线是 0.60，低于这条记为盘整",
        }]),
    )


def build_bond(query):
    bars = _load_bars(query, [BOND_1Y, BOND_5Y])
    y1 = bars.get(BOND_1Y) or []
    y5 = bars.get(BOND_5Y) or []
    algo = "利差等于 5 年收益率减 1 年收益率。利差为负记倒挂，历史分位不低于 60 记陡峭，其余记平坦。平均收益率 20 日变动超过 0.05 个百分点记方向"
    if len(y1) < 30 or len(y5) < 30:
        return _layer(
            "bond", "债券", status="NO_DATA", model_class="曲线规则", algorithm=algo,
            sentence="1 年或 5 年国债收益率样本不足，曲线状态留空。",
        )
    map1 = {d: v for d, v in y1}
    spreads = []
    dates = []
    levels = []
    for d, v5 in y5:
        if d in map1:
            dates.append(d)
            spreads.append(v5 - map1[d])
            levels.append((v5 + map1[d]) / 2.0)
    if len(spreads) < 30:
        return _layer(
            "bond", "债券", status="NO_DATA", model_class="曲线规则", algorithm=algo,
            sentence="1 年与 5 年没有足够的共同日期，曲线状态留空。",
        )
    spread = spreads[-1]
    pct = percentile_of(spreads, spread)
    if spread < 0:
        shape = "倒挂"
    elif pct is not None and pct >= 60:
        shape = "陡峭"
    else:
        shape = "平坦"
    delta = diff_over(levels, 20)
    if delta is None or abs(delta) <= 0.05:
        direction = "利率持平"
    elif delta > 0:
        direction = "利率上行"
    else:
        direction = "利率下行"
    y1_now = map1[dates[-1]]
    y5_now = {d: v for d, v in y5}[dates[-1]]
    delta_text = f"{delta * 100:.1f} 个基点" if delta is not None else "—"
    sentence = (
        f"5 年收益率 {_fmt(y5_now, 4)}，1 年收益率 {_fmt(y1_now, 4)}，"
        f"利差 {_fmt(spread, 4)} 个百分点，历史分位 {_fmt(pct, 1)}，曲线记为{shape}。"
        f"两条收益率的平均近 20 个共同日变动 {delta_text}，{direction}。"
        f"收盘列是收益率，日期 {dates[-1]}。"
    )
    return _layer(
        "bond", "债券", state=shape, detail=direction,
        model_class="曲线规则", algorithm=algo,
        decider_label="利差历史分位",
        decider_text=f"{_fmt(spread, 4)}（分位 {_fmt(pct, 1)}）",
        sentence=sentence, as_of=dates[-1],
        evidence=[
            {"name": "1年国债收益率", "value": _fmt(y1_now, 4), "note": "单位是收益率百分数"},
            {"name": "5年国债收益率", "value": _fmt(y5_now, 4), "note": "单位是收益率百分数"},
            {"name": "利差", "value": _fmt(spread, 4), "note": f"历史分位 {_fmt(pct, 1)}"},
        ],
        figures=[
            {
                "kind": "line",
                "title": "5年减1年利差",
                "points": _points(spreads, 60, 4),
                "caption": "单位是百分点",
            },
            {
                "kind": "meter",
                "title": "利差历史分位",
                "value": None if pct is None else round(float(pct), 1),
                "min": 0,
                "max": 100,
                "mark": 60,
                "caption": "琥珀线是 60。利差为负时状态记倒挂",
            },
            {
                "kind": "curve",
                "title": "1年与5年收益率",
                "points": [
                    {"name": "1年", "value": round(float(y1_now), 4)},
                    {"name": "5年", "value": round(float(y5_now), 4)},
                ],
                "caption": "收盘列是收益率百分数",
            },
        ],
    )


def _align_ratio(left, right):
    right_map = {d: v for d, v in right}
    dates, ratios = [], []
    for d, v in left:
        base = right_map.get(d)
        if base not in (None, 0):
            dates.append(d)
            ratios.append(v / base)
    return dates, ratios


def build_commodity(query):
    bars = _load_bars(query, [COPPER, GOLD, BRENT])
    copper = bars.get(COPPER) or []
    gold = bars.get(GOLD) or []
    brent = bars.get(BRENT) or []
    algo = "铜金比对照自身历史分位：不低于 60 记工业需求偏强，不高于 40 记偏弱。伦敦金 20 日变动超过 2% 记避险方向"
    dates, ratios = _align_ratio(copper, gold)
    if len(ratios) < 60 or len(gold) < 21:
        return _layer(
            "commodity", "商品", status="NO_DATA", model_class="比价与动量规则", algorithm=algo,
            sentence="铜或黄金的共同日期不足，商品状态留空。",
        )
    pct = percentile_of(ratios, ratios[-1])
    if pct is not None and pct >= 60:
        industry = "工业需求偏强"
    elif pct is not None and pct <= 40:
        industry = "工业需求偏弱"
    else:
        industry = "工业需求中性"
    gold_chg = change_over([v for _, v in gold], 20)
    if gold_chg is None or abs(gold_chg) <= 0.02:
        hedge = "避险持平"
    elif gold_chg > 0:
        hedge = "避险升温"
    else:
        hedge = "避险降温"
    brent_chg = change_over([v for _, v in brent], 20) if brent else None
    brent_text = f"{brent_chg * 100:.2f}%" if brent_chg is not None else "—"
    gold_text = f"{gold_chg * 100:.2f}%" if gold_chg is not None else "—"
    sentence = (
        f"铜金比 {_fmt(ratios[-1], 4)}，历史分位 {_fmt(pct, 1)}，{industry}，共同日期 {dates[-1]}。"
        f"伦敦金近 20 个观测变动 {gold_text}，{hedge}。"
        f"布伦特近 20 个观测变动 {brent_text}。"
        f"三条序列单位不同，不放进同一个状态模型。"
    )
    return _layer(
        "commodity", "商品", state=industry, detail=hedge,
        model_class="比价与动量规则", algorithm=algo,
        decider_label="铜金比历史分位",
        decider_text=f"{_fmt(ratios[-1], 4)}（分位 {_fmt(pct, 1)}）",
        sentence=sentence, as_of=dates[-1],
        evidence=[
            {"name": "铜金比", "value": _fmt(ratios[-1], 4), "note": f"历史分位 {_fmt(pct, 1)}，日期 {dates[-1]}"},
            {"name": "伦敦金20日变动", "value": gold_text, "note": gold[-1][0] if gold else ""},
            {"name": "布伦特20日变动", "value": brent_text, "note": brent[-1][0] if brent else ""},
        ],
        figures=[
            {
                "kind": "line",
                "title": "铜金比",
                "points": _points(ratios, 60, 4),
                "caption": f"历史分位 {_fmt(pct, 1)}",
            },
            {
                "kind": "meter",
                "title": "铜金比历史分位",
                "value": None if pct is None else round(float(pct), 1),
                "min": 0,
                "max": 100,
                "mark": 60,
                "caption": "不低于 60 记工业需求偏强，不高于 40 记偏弱",
            },
            {
                "kind": "bars",
                "title": "近20个观测涨跌",
                "unit": "%",
                "bars": [
                    item for item in (
                        None if gold_chg is None else {"name": "伦敦金", "value": round(gold_chg * 100, 2)},
                        None if brent_chg is None else {"name": "布伦特", "value": round(brent_chg * 100, 2)},
                    ) if item
                ],
            },
        ],
    )


def build_equity(query):
    algo = "指数收益上的对角协方差高斯隐马尔可夫模型；PELT 只作确认；涨跌家数占比与站上 20 日均线占比用阈值"
    hmm_rows = query(
        "SELECT toString(trade_date), regime_label, posterior, model_version "
        "FROM ads.regime_hmm FINAL "
        f"WHERE model_version = '{HMM_VERSION}' "
        "ORDER BY trade_date DESC LIMIT 1"
    )
    if not hmm_rows:
        return _layer(
            "equity", "股票", status="NO_DATA",
            model_class="无监督状态，加横截面规则", algorithm=algo,
            sentence=f"{HMM_VERSION} 没有结果，股票状态留空。",
        )
    hmm_day, label, posterior, version = hmm_rows[0]
    posterior = _num(posterior)
    from core.allocation import allocation_hint
    from core.regime_label import hmm_label_to_regime

    regime = hmm_label_to_regime(str(label))
    hint = allocation_hint(regime)
    state = _REGIME_CN.get(regime, "震荡")
    base_rows = query(
        "SELECT toString(trade_date), regime, model_version "
        "FROM ads.regime_verdict FINAL ORDER BY trade_date DESC LIMIT 1"
    )
    metric_rows = query(
        "SELECT metric_num FROM ads.model_metric FINAL "
        f"WHERE model_version = '{HMM_VERSION}' AND metric_name = 'oos_is_ratio' LIMIT 1"
    )
    breadth_rows = query(
        "SELECT toString(trade_date), n_equities, n_advancers, n_decliners, pct_above_ma20 "
        "FROM ods.market_breadth FINAL ORDER BY trade_date DESC LIMIT 1"
    )
    cp_rows = query(
        "SELECT count(), argMax(toString(end_date), end_date), argMax(seg_mean, end_date) "
        "FROM ads.changepoint_segment FINAL "
        f"WHERE series = 'mkt_ret_1d' AND model_version = '{PELT_VERSION}'"
    )
    strip_rows = query(
        "SELECT regime_label FROM ads.regime_hmm FINAL "
        f"WHERE model_version = '{HMM_VERSION}' "
        "ORDER BY trade_date DESC LIMIT 60"
    )
    ratio = _num(metric_rows[0][0]) if metric_rows else None
    ratio_text = ""
    if ratio is not None:
        ratio_text = f"样本外相对样本内似然比 {_fmt(ratio)}。"
        if ratio > 1.15:
            ratio_text += "该比值高于 1.15，方向要连同后验一起看。"
    baseline = None
    if base_rows:
        base_code = str(base_rows[0][1])
        baseline = {
            "trade_date": _ymd(base_rows[0][0]),
            "regime": base_code,
            "label": _REGIME_CN.get(base_code, base_code),
            "model_version": str(base_rows[0][2]),
            "model_class": "规则基线",
        }
        base_text = (
            f"规则基线 {baseline['model_version']} 在 {baseline['trade_date']} 为 {baseline['label']}。"
        )
    else:
        base_text = "该日没有规则基线。"
    changepoint = None
    if cp_rows and int(cp_rows[0][0] or 0) > 0:
        n_seg = int(cp_rows[0][0])
        changepoint = {
            "model_version": PELT_VERSION,
            "series": "mkt_ret_1d",
            "n_segments": n_seg,
            "end_date": _ymd(cp_rows[0][1]),
            "seg_mean": _num(cp_rows[0][2]),
        }
        cp_text = (
            f"PELT {PELT_VERSION} 对指数日收益分出 {n_seg} 段，"
            f"最近一段到 {changepoint['end_date']}，段内日均收益 {_fmt(changepoint['seg_mean'], 5)}。"
        )
        if n_seg <= 1:
            cp_text += "变点没有拆出新段。"
    else:
        cp_text = "指数收益的 PELT 分段还没有写入。"
    evidence = [
        {"name": "HMM 标签", "value": str(label), "note": f"{version}，交易日 {_ymd(hmm_day)}"},
        {"name": "后验概率", "value": _fmt(posterior, 4), "note": "决定牛、熊、震荡映射之前的状态置信"},
    ]
    breadth_text = "宽度样本还没有写入。"
    detail = ""
    ma_pct = None
    if breadth_rows:
        bday, n_eq, n_up, n_down, ma20 = breadth_rows[0]
        n_up = int(n_up or 0)
        n_down = int(n_down or 0)
        ma = _num(ma20)
        adv = (n_up / (n_up + n_down)) if (n_up + n_down) else None
        ma_pct = None if ma is None else (ma if ma > 1.5 else ma * 100.0)
        wide = adv is not None and ma_pct is not None and adv >= 0.5 and ma_pct >= 50
        detail = "宽度宽" if wide else "宽度窄"
        adv_text = f"{adv * 100:.1f}%" if adv is not None else "—"
        ma_text = f"{ma_pct:.1f}%" if ma_pct is not None else "—"
        breadth_text = (
            f"宽度日期 {_ymd(bday)}，样本 {int(n_eq or 0)} 只，上涨家数占比 {adv_text}，"
            f"站上 20 日均线 {ma_text}，宽度记为{'宽' if wide else '窄'}。"
        )
        evidence.append({"name": "上涨家数占比", "value": adv_text, "note": breadth_text})
        evidence.append({"name": "站上20日均线", "value": ma_text, "note": f"样本 {int(n_eq or 0)} 只"})
    if ratio is not None:
        evidence.append({"name": "样本外似然比", "value": _fmt(ratio), "note": HMM_VERSION})
    sentence = (
        f"{version} 给出{label}，后验 {_fmt(posterior, 4)}，映射为{state}。"
        f"{ratio_text}{base_text}{cp_text}{breadth_text}"
        f"规则 {hint['method']} 方向{hint['direction']}，"
        f"权益权重 {hint['equity_weight']:.2f}，防御权重 {hint['defensive_weight']:.2f}。"
    )
    return _layer(
        "equity", "股票", state=state, detail=detail,
        model_class="无监督状态，加横截面规则", algorithm=algo,
        decider_label="HMM 后验",
        decider_text=f"{_fmt(posterior, 4)} → {label}",
        sentence=sentence, as_of=_ymd(hmm_day),
        evidence=evidence,
        regime=regime,
        direction=hint["direction"],
        equity_weight=hint["equity_weight"],
        defensive_weight=hint["defensive_weight"],
        oos_is_ratio=ratio,
        baseline=baseline,
        changepoint=changepoint,
        figures=[
            {
                "kind": "meter",
                "title": "HMM 后验",
                "value": None if posterior is None else round(float(posterior), 4),
                "min": 0,
                "max": 1,
                "caption": str(label),
            },
            {
                "kind": "strip",
                "title": "近 60 个交易日状态",
                "states": [hmm_label_to_regime(str(row[0])) for row in reversed(strip_rows)],
                "caption": "从左到右变新。绿是牛市，红是熊市，琥珀是震荡",
            },
            {
                "kind": "meter",
                "title": "站上20日均线占比",
                "value": None if ma_pct is None else round(float(ma_pct), 1),
                "min": 0,
                "max": 100,
                "mark": 50,
                "caption": "琥珀线是 50。宽度还要同时看上涨家数占比",
            },
        ],
    )


def assemble_asset_states(query, today: date | None = None) -> dict:
    today = today or datetime.now().date()
    builders = (
        ("macro", "宏观", lambda q: build_macro(q, today)),
        ("fx", "汇率", build_fx),
        ("bond", "债券", build_bond),
        ("commodity", "商品", build_commodity),
        ("equity", "股票", build_equity),
    )
    layers = []
    for layer_id, title, build in builders:
        try:
            layers.append(build(query))
        except Exception as exc:  # noqa: BLE001
            layers.append(_layer(
                layer_id, title, status="ERROR",
                sentence="这一层读取或计算失败，状态留空。",
                error=type(exc).__name__,
            ))
    return {
        "status": "OK",
        "as_of": today.isoformat(),
        "order": ["宏观", "汇率", "债券", "商品", "股票"],
        "layers": layers,
    }
