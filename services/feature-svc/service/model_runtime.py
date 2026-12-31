"""按模型编号读取或现算。状态页和配置权重不走这里。"""
from __future__ import annotations

import json
import os
from datetime import date
from urllib.parse import unquote, urlparse

from core.models.align import (
    bond_sign,
    commodity_sign,
    equity_sign,
    fx_sign,
    macro_sign,
    pair_agreement,
)
from core.models.gates import patch_error, shape_refusal
from core.models.registry import BY_ID, MODELS, inputs_for
from core.models.single import bond_switch, gold_switch, macro_switch, slope_profile, slope_state

CROSS_VERSION = "hmm-cross-diag-v1"
HMM_VERSION = "hmm-gauss-diag-v2"
PELT_VERSION = "pelt-l2-v1"


def _fmt(value, digits=2) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    if number != number:
        return "—"
    return f"{number:.{digits}f}"


def _as_list(value) -> list:
    if isinstance(value, list):
        return value
    if isinstance(value, (bytes, bytearray)):
        value = value.decode("utf-8")
    if isinstance(value, str) and value:
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return []
        return parsed if isinstance(parsed, list) else []
    return []


def _normalize(row: dict) -> dict:
    out = dict(row)
    out["enabled"] = int(bool(out.get("enabled")))
    out["publish_to"] = _as_list(out.get("publish_to"))
    out["min_obs"] = int(out.get("min_obs") or 0)
    return out


def _connect():
    import pymysql
    import pymysql.cursors
    url = os.environ.get("MYSQL_URL", "").strip()
    if not url:
        raise RuntimeError("没有 MYSQL_URL")
    parsed = urlparse(url)
    return pymysql.connect(
        host=parsed.hostname or "mysql",
        port=parsed.port or 3306,
        user=unquote(parsed.username or "regime"),
        password=unquote(parsed.password or ""),
        database=(parsed.path or "/regime").lstrip("/") or "regime",
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        autocommit=True,
        connect_timeout=3,
    )


def load_catalog(asset_class: str | None = None) -> tuple[list[dict], str]:
    """目录以 MySQL 为准。表不在或连不上时退回种子，来源记为 seed。"""
    try:
        conn = _connect()
    except Exception:
        rows = [_normalize(row) for row in MODELS]
        if asset_class:
            rows = [row for row in rows if row["asset_class"] == asset_class]
        return rows, "seed"
    try:
        sql = (
            "SELECT model_id, version, asset_class, title, algorithm, explanation, "
            "constraints, code_ref, data_shape, min_obs, enabled, publish_to, "
            "effectiveness_status, effectiveness_note FROM model_catalog"
        )
        params: tuple = ()
        if asset_class:
            sql += " WHERE asset_class=%s"
            params = (asset_class,)
        sql += " ORDER BY asset_class, model_id"
        with conn.cursor() as cur:
            cur.execute(sql, params)
            found = [_normalize(row) for row in cur.fetchall()]
    except Exception:
        found = []
    finally:
        conn.close()
    if not found:
        rows = [_normalize(row) for row in MODELS]
        if asset_class:
            rows = [row for row in rows if row["asset_class"] == asset_class]
        return rows, "seed"
    return found, "mysql"


def load_one(model_id: str) -> tuple[dict | None, str]:
    rows, source = load_catalog()
    for row in rows:
        if row["model_id"] == model_id:
            return row, source
    return None, source


def apply_patch(model_id: str, enabled: bool | None, publish_to: list[str] | None) -> dict:
    row, source = load_one(model_id)
    if row is None:
        return {"ok": False, "status": 404, "detail": "没有这个模型"}
    if source != "mysql":
        return {"ok": False, "status": 503, "detail": "模型目录尚未建表"}
    message = patch_error(row, enabled, publish_to)
    if message:
        return {"ok": False, "status": 400, "detail": message}
    sets = []
    params: list = []
    if enabled is not None:
        sets.append("enabled=%s")
        params.append(1 if enabled else 0)
    if publish_to is not None:
        sets.append("publish_to=%s")
        params.append(json.dumps(publish_to, ensure_ascii=False))
    if not sets:
        return {"ok": True, "row": row}
    params.extend([model_id, row["version"]])
    conn = _connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"UPDATE model_catalog SET {', '.join(sets)} WHERE model_id=%s AND version=%s",
                params,
            )
    finally:
        conn.close()
    updated, _source = load_one(model_id)
    return {"ok": True, "row": updated or row}


def _bars_sql(query, symbols: list[str]) -> dict[str, list[tuple[str, float]]]:
    listed = ",".join("'" + item.replace("'", "") + "'" for item in symbols)
    rows = query(
        "SELECT symbol, toString(trade_date), close FROM dwd.bar_daily "
        f"WHERE symbol IN ({listed}) ORDER BY symbol, trade_date"
    )
    out = {symbol: [] for symbol in symbols}
    for symbol, trade_date, close in rows:
        try:
            value = float(close)
        except (TypeError, ValueError):
            continue
        out.setdefault(str(symbol), []).append((str(trade_date)[:10], value))
    return out


def _empty(message: str) -> dict:
    return {"status": "NO_DATA", "state": "", "sentence": "", "as_of": "", "evidence": [], "message": message}


def _macro_columns(query, today: date):
    from service.asset_states import CPI, M2, PMI, SHIBOR, _load_macro, _parse_day, static_factor
    grouped = _load_macro(query)
    by_month: dict[str, dict] = {}
    for code in (PMI, CPI, M2, SHIBOR):
        for row in grouped[code]:
            released = _parse_day(row[2])
            if released is None or released > today:
                continue
            by_month.setdefault(row[1][:7], {})[code] = row[3]
    months = sorted(month for month, cols in by_month.items() if len(cols) == 4)
    columns = [[by_month[month][code] for month in months] for code in (PMI, CPI, M2, SHIBOR)]
    return months, columns, grouped, static_factor


def evaluate(model_id: str, query, today: date | None = None, given_shape: str | None = None) -> dict:
    row = BY_ID.get(model_id)
    stored, source = load_one(model_id)
    meta = stored or row
    if meta is None:
        return _empty("没有这个模型")
    if given_shape is not None:
        refused = shape_refusal(meta["data_shape"], given_shape)
        if refused is not None:
            return {**_card(meta, source), **refused}
    today = today or date.today()
    body = _dispatch(model_id, meta, query, today)
    card = _card(meta, source)
    card.update(body)
    card["inputs"] = inputs_for(meta["model_id"], meta["version"])
    return card


def _card(meta: dict, source: str) -> dict:
    return {
        "model_id": meta["model_id"],
        "version": meta["version"],
        "asset_class": meta["asset_class"],
        "title": meta["title"],
        "algorithm": meta["algorithm"],
        "explanation": meta["explanation"],
        "constraints": meta["constraints"],
        "code_ref": meta["code_ref"],
        "data_shape": meta["data_shape"],
        "min_obs": meta["min_obs"],
        "enabled": meta["enabled"],
        "publish_to": meta["publish_to"],
        "effectiveness_status": meta["effectiveness_status"],
        "effectiveness_note": meta["effectiveness_note"],
        "catalog_source": source,
    }


def _dispatch(model_id: str, meta: dict, query, today: date) -> dict:
    if model_id == "model.macro_pmi_rule":
        return _pmi(query, today)
    if model_id == "model.macro_factor":
        return _factor(query, today)
    if model_id == "model.macro_ms":
        return _macro_ms(query, today)
    if model_id == "model.fx_ms":
        return _fx_ms(query)
    if model_id == "model.fx_slope":
        return _fx_slope(query)
    if model_id == "model.bond_spread":
        return _bond_spread(query)
    if model_id == "model.bond_ms":
        return _bond_ms(query)
    if model_id == "model.cmd_ratio":
        return _cmd_ratio(query)
    if model_id == "model.cmd_ms":
        return _cmd_ms(query)
    if model_id == "model.eq_hmm":
        return _eq_hmm(query)
    if model_id == "model.eq_pelt":
        return _eq_pelt(query)
    if model_id == "model.eq_baseline":
        return _eq_baseline(query)
    if model_id == "model.eq_factor":
        return _eq_factor(query)
    if model_id == "model.allocation_rule":
        return _allocation(query)
    if model_id == "model.cross_align":
        return _align(query, today)
    if model_id == "model.cross_hmm":
        return _cross_hmm(query)
    return _empty("这个模型还没有计算入口")


def _pmi(query, today: date) -> dict:
    from service.asset_states import PMI, _latest_released
    _months, _columns, grouped, _factor = _macro_columns(query, today)
    latest = _latest_released(grouped.get(PMI) or [], today)
    if latest is None:
        return _empty("制造业 PMI 没有已发布的数值。")
    state = "扩张" if latest[3] >= 50 else "收缩"
    return {
        "status": "OK",
        "state": state,
        "as_of": latest[1],
        "decider": {"name": "PMI", "value": latest[3]},
        "sentence": f"制造业 PMI {_fmt(latest[3])}，发布日 {latest[2]}，记为{state}。",
        "evidence": [{"name": "制造业PMI", "value": _fmt(latest[3]), "note": f"统计期 {latest[1]}"}],
    }


def _factor(query, today: date) -> dict:
    months, columns, _grouped, static_factor = _macro_columns(query, today)
    factor = static_factor(columns) if len(months) >= 12 else None
    if factor is None:
        return _empty("四个宏观指标的共同月份不足 12 个。")
    state = "扩张" if factor["latest"] >= factor["median"] else "收缩"
    return {
        "status": "OK",
        "state": state,
        "as_of": months[-1],
        "decider": {"name": "因子得分", "value": factor["latest"]},
        "sentence": (
            f"第一主成分 {_fmt(factor['latest'], 3)}，中位数 {_fmt(factor['median'], 3)}，"
            f"记为{state}。解释方差 {_fmt(factor['explained'] * 100, 1)}%。"
        ),
        "evidence": [
            {"name": "因子得分", "value": _fmt(factor["latest"], 3), "note": f"共同月份 {months[-1]}"},
            {"name": "历史中位数", "value": _fmt(factor["median"], 3), "note": f"{len(months)} 个月"},
        ],
    }


def _macro_ms(query, today: date) -> dict:
    months, columns, _grouped, static_factor = _macro_columns(query, today)
    factor = static_factor(columns) if len(months) >= 12 else None
    if factor is None or len(factor["scores"]) < 24:
        return _empty("共同月份少于 24 个，因子切换不拟合。")
    fitted = macro_switch(factor["scores"], min_n=24)
    if fitted is None:
        return _empty("因子得分的两个状态没有分开。")
    return {
        "status": "OK",
        "state": fitted["state"],
        "as_of": months[-1],
        "decider": {"name": "决定状态的后验", "value": fitted["decider"]},
        "sentence": (
            f"因子得分两状态切换记为{fitted['state']}，后验 {_fmt(fitted['decider'], 4)}。"
            f"共同月份 {len(months)} 个，截止 {months[-1]}。"
        ),
        "evidence": [
            {"name": "低均值后验", "value": _fmt(fitted["post_low"], 4), "note": "得分偏低的一侧"},
            {"name": "高均值后验", "value": _fmt(fitted["post_high"], 4), "note": "得分偏高的一侧"},
        ],
    }


def _fx_levels(query):
    from service.asset_states import FX
    return _bars_sql(query, [FX]).get(FX) or []


def _fx_ms(query) -> dict:
    from core.models.markov import two_state_markov
    series = _fx_levels(query)
    if len(series) < 61:
        return _empty("美元兑人民币中间价样本不足。")
    levels = [value for _day, value in series]
    fitted = two_state_markov(levels)
    if fitted is None:
        state, decider = "盘整", None
    elif fitted["post_high"] >= 0.60 and fitted["post_high"] >= fitted["post_low"]:
        state, decider = "贬值", fitted["post_high"]
    elif fitted["post_low"] >= 0.60:
        state, decider = "升值", fitted["post_low"]
    else:
        state, decider = "盘整", max(fitted["post_low"], fitted["post_high"])
    return {
        "status": "OK",
        "state": state,
        "as_of": series[-1][0],
        "decider": {"name": "决定状态的后验", "value": decider},
        "sentence": f"中间价 {_fmt(levels[-1], 4)}（{series[-1][0]}），对数变动切换记为{state}。",
        "evidence": [{"name": "中间价", "value": _fmt(levels[-1], 4), "note": series[-1][0]}],
    }


def _fx_slope(query) -> dict:
    series = _fx_levels(query)
    levels = [value for _day, value in series]
    profile = slope_profile(levels)
    if profile is None:
        return _empty("中间价样本短于 80 个观测，斜率留空。")
    state = slope_state(profile["percentile"])
    return {
        "status": "OK",
        "state": state,
        "as_of": series[-1][0],
        "decider": {"name": "斜率历史分位", "value": profile["percentile"]},
        "sentence": (
            f"60 日斜率 {_fmt(profile['slope'], 6)}，历史分位 {_fmt(profile['percentile'], 1)}，记为{state}。"
            f"{profile['effectiveness_note']}"
        ),
        "effectiveness_status": profile["effectiveness_status"],
        "effectiveness_note": profile["effectiveness_note"],
        "evidence": [
            {"name": "斜率", "value": _fmt(profile["slope"], 6), "note": "中间价对时间，不取对数"},
            {"name": "同号比例", "value": _fmt(profile["hit_rate"], 2), "note": f"样本 {profile['n_hit']}"},
        ],
    }


def _spreads(query):
    from service.asset_states import BOND_1Y, BOND_5Y
    bars = _bars_sql(query, [BOND_1Y, BOND_5Y])
    y1 = {day: value for day, value in bars.get(BOND_1Y) or []}
    dates, spreads = [], []
    for day, value in bars.get(BOND_5Y) or []:
        if day in y1:
            dates.append(day)
            spreads.append(value - y1[day])
    return dates, spreads


def _bond_spread(query) -> dict:
    from service.asset_states import percentile_of
    dates, spreads = _spreads(query)
    if len(spreads) < 30:
        return _empty("1 年与 5 年没有足够的共同日期。")
    spread = spreads[-1]
    pct = percentile_of(spreads, spread)
    if spread < 0:
        state = "倒挂"
    elif pct is not None and pct >= 60:
        state = "陡峭"
    else:
        state = "平坦"
    return {
        "status": "OK",
        "state": state,
        "as_of": dates[-1],
        "decider": {"name": "利差", "value": spread},
        "sentence": f"5 年减 1 年利差 {_fmt(spread, 4)} 个百分点，历史分位 {_fmt(pct, 1)}，曲线记为{state}。",
        "evidence": [{"name": "利差", "value": _fmt(spread, 4), "note": "收益率之差，没有取对数"}],
    }


def _bond_ms(query) -> dict:
    dates, spreads = _spreads(query)
    fitted = bond_switch(spreads)
    if fitted is None:
        return _empty("利差分差分不足或两个状态没有分开。")
    return {
        "status": "OK",
        "state": fitted["state"],
        "as_of": dates[-1],
        "decider": {"name": "决定状态的后验", "value": fitted["decider"]},
        "sentence": (
            f"利差一阶差分的两状态切换记为{fitted['state']}，后验 {_fmt(fitted['decider'], 4)}。"
            "差分可以为负，没有取对数。"
        ),
        "evidence": [
            {"name": "当前利差", "value": _fmt(spreads[-1], 4), "note": dates[-1]},
            {"name": "高均值后验", "value": _fmt(fitted["post_high"], 4), "note": "走阔一侧"},
        ],
    }


def _cmd_ratio(query) -> dict:
    from service.asset_states import BRENT, COPPER, GOLD, _align_ratio, change_over, percentile_of
    bars = _bars_sql(query, [COPPER, GOLD, BRENT])
    dates, ratios = _align_ratio(bars.get(COPPER) or [], bars.get(GOLD) or [])
    if len(ratios) < 60:
        return _empty("铜或黄金的共同日期不足。")
    pct = percentile_of(ratios, ratios[-1])
    if pct is not None and pct >= 60:
        state = "工业需求偏强"
    elif pct is not None and pct <= 40:
        state = "工业需求偏弱"
    else:
        state = "工业需求中性"
    gold = [value for _day, value in bars.get(GOLD) or []]
    gold_chg = change_over(gold, 20)
    return {
        "status": "OK",
        "state": state,
        "as_of": dates[-1],
        "decider": {"name": "铜金比历史分位", "value": pct},
        "sentence": (
            f"铜金比 {_fmt(ratios[-1], 4)}，历史分位 {_fmt(pct, 1)}，{state}。"
            f"伦敦金 20 日变动 {_fmt(None if gold_chg is None else gold_chg * 100)}%。"
        ),
        "evidence": [{"name": "铜金比", "value": _fmt(ratios[-1], 4), "note": "布伦特不进入状态"}],
    }


def _cmd_ms(query) -> dict:
    from service.asset_states import GOLD
    series = _bars_sql(query, [GOLD]).get(GOLD) or []
    fitted = gold_switch([value for _day, value in series])
    if fitted is None:
        return _empty("伦敦金样本不足，或两个状态没有分开。")
    return {
        "status": "OK",
        "state": fitted["state"],
        "as_of": series[-1][0],
        "decider": {"name": "决定状态的后验", "value": fitted["decider"]},
        "sentence": f"伦敦金对数变动切换记为{fitted['state']}，后验 {_fmt(fitted['decider'], 4)}。铜和布伦特不在这个模型里。",
        "evidence": [{"name": "伦敦金", "value": _fmt(series[-1][1], 2), "note": series[-1][0]}],
    }


def _eq_hmm(query) -> dict:
    rows = query(
        "SELECT toString(trade_date), regime_label, posterior, model_version "
        "FROM ads.regime_hmm FINAL WHERE model_version = %(mv)s ORDER BY trade_date DESC LIMIT 1",
        {"mv": HMM_VERSION},
    )
    if not rows:
        return _empty("股票隐马尔可夫结果还没有写入。")
    day, label, posterior, version = rows[0]
    metric = query(
        "SELECT metric_num FROM ads.model_metric FINAL "
        "WHERE model_version = %(mv)s AND metric_name = 'oos_is_ratio' LIMIT 1",
        {"mv": HMM_VERSION},
    )
    ratio = float(metric[0][0]) if metric and metric[0][0] is not None else None
    sentence = f"{version} 在 {str(day)[:10]} 的标签是 {label}，后验 {_fmt(posterior, 4)}。"
    if ratio is not None:
        sentence += f"样本外相对样本内似然比 {_fmt(ratio, 4)}。"
        if ratio > 1.15:
            sentence += "该比值高于 1.15，要连同后验一起看。"
    return {
        "status": "OK",
        "state": str(label),
        "as_of": str(day)[:10],
        "decider": {"name": "后验", "value": posterior},
        "sentence": sentence,
        "evidence": [{"name": "标签", "value": str(label), "note": str(version)}],
    }


def _eq_pelt(query) -> dict:
    rows = query(
        "SELECT segment_id, toString(start_date), toString(end_date), n_days, seg_mean "
        "FROM ads.changepoint_segment FINAL "
        "WHERE model_version = %(mv)s AND series = 'mkt_ret_1d' ORDER BY segment_id",
        {"mv": PELT_VERSION},
    )
    if not rows:
        return _empty("指数收益的 PELT 分段还没有写入。")
    segments = [
        {
            "segment_id": int(row[0]),
            "start_date": str(row[1])[:10],
            "end_date": str(row[2])[:10],
            "n_days": int(row[3]),
            "seg_mean": row[4],
        }
        for row in rows
    ]
    last = segments[-1]
    sentence = f"PELT {PELT_VERSION} 分出 {len(segments)} 段，最近一段到 {last['end_date']}。"
    if len(segments) <= 1:
        sentence += "当前惩罚下没有拆出新段。"
    return {
        "status": "OK",
        "state": f"{len(segments)} 段",
        "as_of": last["end_date"],
        "decider": {"name": "段数", "value": len(segments)},
        "sentence": sentence,
        "segments": segments,
        "evidence": [{"name": "最近段日均收益", "value": _fmt(last["seg_mean"], 5), "note": last["end_date"]}],
    }


def _eq_baseline(query) -> dict:
    rows = query(
        "SELECT toString(trade_date), regime, model_version FROM ads.regime_verdict FINAL "
        "ORDER BY trade_date DESC LIMIT 1"
    )
    if not rows:
        return _empty("规则基线还没有写入。")
    day, regime, version = rows[0]
    names = {"BULL": "牛市", "BEAR": "熊市", "RANGE": "震荡"}
    label = names.get(str(regime), str(regime))
    return {
        "status": "OK",
        "state": label,
        "as_of": str(day)[:10],
        "decider": {"name": "规则代码", "value": regime},
        "sentence": f"规则基线 {version} 在 {str(day)[:10]} 为 {label}。这不是隐马尔可夫标签。",
        "evidence": [{"name": "规则代码", "value": str(regime), "note": str(version)}],
    }


def _eq_factor(query) -> dict:
    day_rows = query(
        "SELECT toString(max(trade_date)) FROM dws.stock_factor_score "
        "WHERE model_version = 'xs-factor-v1'"
    )
    if not day_rows or not day_rows[0][0]:
        return _empty("横截面打分还没有写入。")
    day = str(day_rows[0][0])[:10]
    rows = query(
        "SELECT symbol, score FROM dws.stock_factor_score FINAL "
        "WHERE model_version = 'xs-factor-v1' AND method = 'equal_weight' AND trade_date = %(d)s "
        "ORDER BY score DESC LIMIT 8",
        {"d": date.fromisoformat(day)},
    )
    scores = [{"symbol": str(row[0]), "score": row[1]} for row in rows]
    return {
        "status": "OK",
        "state": "横截面得分",
        "as_of": day,
        "decider": {"name": "最高分", "value": scores[0]["score"] if scores else None},
        "sentence": f"{day} 的等权横截面得分已列出前 {len(scores)} 名。绝对 IC 小于 0.025，不写成稳定 alpha。",
        "scores": scores,
        "evidence": [{"name": "样本日", "value": day, "note": "xs-factor-v1"}],
    }


def _allocation(query) -> dict:
    from core.allocation import allocation_hint
    from core.regime_label import hmm_label_to_regime
    latest = _eq_hmm(query)
    if latest.get("status") != "OK":
        return _empty("没有股票状态，配置规则留空。")
    regime = hmm_label_to_regime(str(latest.get("state")))
    hint = allocation_hint(regime)
    return {
        "status": "OK",
        "state": hint["direction"],
        "as_of": latest.get("as_of") or "",
        "decider": {"name": "股票状态代码", "value": regime},
        "sentence": (
            f"{hint['basis']}输入是股票状态 {regime}，不是联合模型，也不是 ERP。"
        ),
        "evidence": [
            {"name": "权益权重", "value": f"{hint['equity_weight']:.2f}", "note": hint["method"]},
            {"name": "防御权重", "value": f"{hint['defensive_weight']:.2f}", "note": "三档之一，不内插"},
        ],
    }


def _sign_on(history: list[tuple[str, float]], day: str, window: int) -> float | None:
    series = [(item_day, value) for item_day, value in history if item_day <= day]
    if len(series) <= window or series[-window - 1][1] == 0:
        return None
    return series[-1][1] / series[-window - 1][1] - 1.0


def _align(query, today: date) -> dict:
    from service.asset_states import BOND_1Y, BOND_5Y, COPPER, FX, GOLD, PMI, _load_macro, _parse_day, percentile_of
    equity_rows = query(
        "SELECT toString(trade_date), regime_label FROM ads.regime_hmm FINAL "
        "WHERE model_version = %(mv)s ORDER BY trade_date",
        {"mv": HMM_VERSION},
    )
    if not equity_rows:
        return _empty("股票状态序列还没有写入，五层对齐留空。")
    equity = [(str(day)[:10], str(label)) for day, label in equity_rows]
    window = equity[-120:]
    bars = _bars_sql(query, [FX, BOND_1Y, BOND_5Y, COPPER, GOLD])
    fx = bars.get(FX) or []
    y1 = {day: value for day, value in bars.get(BOND_1Y) or []}
    spreads = []
    for day, value in bars.get(BOND_5Y) or []:
        if day in y1:
            spreads.append((day, value - y1[day]))
    copper = bars.get(COPPER) or []
    gold_map = {day: value for day, value in bars.get(GOLD) or []}
    ratios = [(day, value / gold_map[day]) for day, value in copper if gold_map.get(day) not in (None, 0)]
    grouped = _load_macro(query)
    pmi_by_month = {}
    for row in grouped.get(PMI) or []:
        released = _parse_day(row[2])
        if released is not None and released <= today:
            pmi_by_month[row[1][:7]] = row[3]
    eq_signs, fx_signs, bond_signs, cmd_signs, macro_signs = [], [], [], [], []
    for day, label in window:
        eq_signs.append(equity_sign(label))
        fx_signs.append(fx_sign(_sign_on(fx, day, 20)))
        hist = [value for item_day, value in spreads if item_day <= day]
        if hist:
            bond_signs.append(bond_sign(hist[-1], percentile_of(hist, hist[-1])))
        else:
            bond_signs.append(0)
        ratio_hist = [value for item_day, value in ratios if item_day <= day]
        cmd_signs.append(commodity_sign(percentile_of(ratio_hist, ratio_hist[-1]) if ratio_hist else None))
        macro_signs.append(macro_sign(pmi_by_month.get(day[:7])))
    pairs = [
        ("股票与汇率", pair_agreement(eq_signs, fx_signs)),
        ("股票与债券", pair_agreement(eq_signs, bond_signs)),
        ("股票与商品", pair_agreement(eq_signs, cmd_signs)),
        ("股票与宏观", pair_agreement(eq_signs, macro_signs)),
    ]
    last_day, last_label = equity[-1]
    layers = [
        {"name": "股票", "state": last_label, "as_of": last_day},
        {"name": "汇率", "state": _fx_ms(query).get("state") or "—", "as_of": (fx[-1][0] if fx else "")},
        {"name": "债券", "state": _bond_spread(query).get("state") or "—", "as_of": (spreads[-1][0] if spreads else "")},
        {"name": "商品", "state": _cmd_ratio(query).get("state") or "—", "as_of": (ratios[-1][0] if ratios else "")},
        {"name": "宏观", "state": _pmi(query, today).get("state") or "—", "as_of": today.isoformat()},
    ]
    pair_view = [
        {"name": name, "n": item["n"], "rate": item["rate"]}
        for name, item in pairs
    ]
    return {
        "status": "OK",
        "state": "描述性对照",
        "as_of": last_day,
        "decider": {"name": "股票标签", "value": last_label},
        "sentence": (
            f"截止 {last_day}，五层标签并列在下面。同向占比只统计两边都不是中性的交易日，"
            "不能写成分类准确率，也不改变权益权重和防御权重。"
        ),
        "layers": layers,
        "pairs": pair_view,
        "evidence": [
            {
                "name": item["name"],
                "value": "—" if item["rate"] is None else f"{item['rate'] * 100:.1f}%",
                "note": f"可比 {item['n']} 天",
            }
            for item in pair_view
        ],
    }


def _cross_hmm(query) -> dict:
    rows = query(
        "SELECT toString(trade_date), hmm_state, regime_label, posterior, model_version "
        "FROM ads.regime_hmm FINAL WHERE model_version = %(mv)s ORDER BY trade_date DESC LIMIT 1",
        {"mv": CROSS_VERSION},
    )
    metrics = query(
        "SELECT metric_name, metric_num FROM ads.model_metric FINAL WHERE model_version = %(mv)s",
        {"mv": CROSS_VERSION},
    )
    metric_map = {str(name): value for name, value in metrics}
    if not rows:
        return _empty("跨资产联合模型还没有拟合。标签不会映射成牛熊，也不会进入配置权重。")
    day, state, label, posterior, version = rows[0]
    ratio = metric_map.get("oos_is_ratio")
    sentence = (
        f"{version} 在 {str(day)[:10]} 的状态是 {label}，后验 {_fmt(posterior, 4)}。"
        "这个标签不映射成牛市或熊市，也不改变权益权重和防御权重。"
    )
    if ratio is not None:
        sentence += f"样本外相对样本内似然比 {_fmt(ratio, 4)}。"
    return {
        "status": "OK",
        "state": str(label),
        "as_of": str(day)[:10],
        "decider": {"name": "后验", "value": posterior},
        "sentence": sentence,
        "evidence": [
            {"name": "状态编号", "value": str(state), "note": str(version)},
            {"name": "似然比", "value": _fmt(ratio, 4), "note": "高于 1.15 保持有限"},
            {"name": "中位持续天数", "value": _fmt(metric_map.get("median_duration_days"), 1), "note": "短于 5 天保持有限"},
        ],
    }
