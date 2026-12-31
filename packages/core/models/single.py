"""单资产模型的纯计算。缺样本返回 None，不补造标签。"""
from __future__ import annotations

import numpy as np

from core.models.markov import two_state_markov, two_state_on_values


def judge_hit_rate(hit_rate: float | None, n_hit: int) -> tuple[str, str]:
    """斜率符号与其后变动同号的比例。接近一半保持有限。"""
    if hit_rate is None or n_hit < 30:
        return "unevaluated", "同号样本不足 30 个，尚未判断斜率是否有效。"
    if abs(hit_rate - 0.5) < 0.08:
        return "limited", f"斜率符号与其后 20 日变动同号的比例为 {hit_rate:.2f}，接近一半。"
    return "effective", f"同号比例 {hit_rate:.2f}，样本 {n_hit}。这仍不是交易回测。"


def judge_hmm(oos_is: float | None, median_days: float | None, n_overlap: int, min_n: int = 250) -> tuple[str, str]:
    """联合模型的有效性。不把阈值放宽到让结果变成有效。"""
    if n_overlap < min_n:
        return "blocked", f"共同交易日 {n_overlap} 个，不足 {min_n}，未拟合。"
    reasons = []
    if oos_is is None:
        return "unevaluated", "已拟合，但还没有样本外似然比。"
    if oos_is > 1.15:
        reasons.append(f"样本外相对样本内似然比 {oos_is:.4f}，高于 1.15。")
    if median_days is None or median_days < 5:
        shown = "—" if median_days is None else f"{median_days:.1f}"
        reasons.append(f"状态中位持续 {shown} 天，短于 5 天。")
    if reasons:
        return "limited", "".join(reasons) + "可以在研究页查看，不进入配置权重。"
    return "effective", (
        f"似然比 {oos_is:.4f}，中位持续 {median_days:.1f} 天。"
        "标签仍不映射成牛熊，也不进入配置权重。"
    )


def _ols_slope(y: np.ndarray) -> float | None:
    x = np.arange(y.size, dtype=float)
    x = x - x.mean()
    var = float(np.dot(x, x))
    if var < 1e-12:
        return None
    centered = y - y.mean()
    return float(np.dot(x, centered) / var)


def slope_profile(levels, window: int = 60, horizon: int = 20) -> dict | None:
    """水平对时间的滚动斜率，以及斜率符号与其后变动是否同号。"""
    arr = np.asarray(list(levels), dtype=float)
    arr = arr[np.isfinite(arr)]
    if arr.size < window + horizon:
        return None
    slopes = []
    hits = []
    for end in range(window - 1, arr.size - horizon):
        slope = _ols_slope(arr[end - window + 1:end + 1])
        if slope is None or slope == 0:
            continue
        future = float(arr[end + horizon] - arr[end])
        if future == 0:
            continue
        slopes.append(slope)
        hits.append(1.0 if np.sign(slope) == np.sign(future) else 0.0)
    last = _ols_slope(arr[-window:])
    if last is None or not slopes:
        return None
    hist = np.asarray(slopes + [last], dtype=float)
    status, note = judge_hit_rate(float(np.mean(hits)) if hits else None, len(hits))
    return {
        "slope": float(last),
        "percentile": float(np.mean(hist <= last) * 100.0),
        "hit_rate": float(np.mean(hits)) if hits else None,
        "n_hit": len(hits),
        "effectiveness_status": status,
        "effectiveness_note": note,
    }


def slope_state(percentile: float) -> str:
    if percentile >= 60:
        return "斜率偏高"
    if percentile <= 40:
        return "斜率偏低"
    return "斜率中性"


def macro_switch(scores, min_n: int = 24) -> dict | None:
    """月频因子得分上的两状态切换。得分可以为负，不取对数。"""
    fitted = two_state_on_values(scores, min_n=min_n)
    if fitted is None:
        return None
    if fitted["post_high"] >= 0.60 and fitted["post_high"] >= fitted["post_low"]:
        state = "扩张倾向"
        decider = fitted["post_high"]
    elif fitted["post_low"] >= 0.60:
        state = "收缩倾向"
        decider = fitted["post_low"]
    else:
        state = "不区分"
        decider = max(fitted["post_low"], fitted["post_high"])
    return {**fitted, "state": state, "decider": float(decider)}


def bond_switch(spreads) -> dict | None:
    """利差一阶差分上的两状态切换。差分可以为负，禁止取对数。"""
    arr = np.asarray(list(spreads), dtype=float)
    arr = arr[np.isfinite(arr)]
    if arr.size < 61:
        return None
    diffs = np.diff(arr)
    fitted = two_state_on_values(diffs, min_n=60)
    if fitted is None:
        return None
    if fitted["post_high"] >= 0.60 and fitted["post_high"] >= fitted["post_low"]:
        state = "利差走阔"
        decider = fitted["post_high"]
    elif fitted["post_low"] >= 0.60:
        state = "利差走窄"
        decider = fitted["post_low"]
    else:
        state = "利差持平"
        decider = max(fitted["post_low"], fitted["post_high"])
    return {**fitted, "state": state, "decider": float(decider), "n_spread": int(arr.size)}


def gold_switch(levels) -> dict | None:
    """只接受一条正价格序列的对数收益切换。"""
    fitted = two_state_markov(levels)
    if fitted is None:
        return None
    if fitted["post_high"] >= 0.60 and fitted["post_high"] >= fitted["post_low"]:
        state = "上涨"
        decider = fitted["post_high"]
    elif fitted["post_low"] >= 0.60:
        state = "下跌"
        decider = fitted["post_low"]
    else:
        state = "盘整"
        decider = max(fitted["post_low"], fitted["post_high"])
    return {**fitted, "state": state, "decider": float(decider)}
