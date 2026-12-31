"""
模型三：横截面因子打分（150 只真实个股）。

流程
----
1. 因子构造（只用 t 日及之前信息）：
     mom_20d      20 日动量           正向
     mom_60d      60 日动量           正向
     low_vol      -vol_20d            正向（低波动异象）
     reversal_5d  -ret_5d             正向（短期反转）
     ma_dev_20    20 日均线偏离       正向
     quality_dd   -max_drawdown_60d   正向（回撤控制）
     corr_penalty -corr_to_mkt_60d    正向（低 Beta/低相关）
2. 横截面标准化：每日内部做 winsorize(1%,99%) → z-score → 排序百分位。
   **逐日横截面**，因此不会引入时间维度的前视。
3. 因子合成：等权（baseline）与 IC 加权两种。等权作为基线，IC 加权仅在训练窗内估计。
4. 评估：对 t 日打分，计算 t+1..t+5 日前瞻收益，做 IC / 分层收益 / 多空组合。

诚实性约束
----------
- 前瞻收益用**真实**的 dws.daily_features.ret_5d（该列本身就是 5 日收益），对齐后计算。
- 所有 IC、分层收益均为**实算值**。样本不足或指标无意义时明确标注，不补值。
- 与已有 `dws.daily_features` 的特征列严格区分：打分是**横截面复合**，不是新特征。
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

# 因子定义：名称 -> (来源列, 方向)。方向 +1 表示原值越高越好
FACTORS = {
    "mom_20d":      ("mom_20d", +1, "20日动量"),
    "mom_60d":      ("mom_60d", +1, "60日动量"),
    "low_vol":      ("vol_20d", -1, "低波动"),
    "reversal_5d":  ("ret_5d", -1, "5日反转"),
    "ma_dev_20":    ("ma_dev_20", +1, "20日均线偏离"),
    "drawdown":     ("max_drawdown_60d", -1, "60日回撤控制"),
    "low_corr":     ("corr_to_mkt_60d", -1, "低市场相关"),
}


def winsorize(s: pd.Series, lo=0.01, hi=0.99) -> pd.Series:
    n = s.notna().sum()
    if n < 20:
        return s
    ql, qh = s.quantile(lo), s.quantile(hi)
    return s.clip(ql, qh)


def build_factor_panel(feat: pd.DataFrame) -> pd.DataFrame:
    """构造 raw factor panel（未标准化），index = (trade_date, symbol)。"""
    f = feat.copy()
    f["low_vol"] = -f["vol_20d"]
    f["reversal_5d"] = -f["ret_5d"]
    f["drawdown"] = -f["max_drawdown_60d"]
    f["low_corr"] = -f["corr_to_mkt_60d"]
    cols = [v[0] for v in FACTORS.values()]
    return f[["trade_date", "symbol"] + cols]


def cross_section_zscore(panel: pd.DataFrame, col: str) -> pd.Series:
    """逐日横截面 winsorize + z-score + 百分位映射。"""
    g = panel.groupby("trade_date")[col]
    w = g.transform(lambda s: winsorize(s))
    mu, sd = w.groupby(panel["trade_date"]).transform("mean"), w.groupby(panel["trade_date"]).transform("std")
    z = (w - mu) / sd.replace(0.0, np.nan)
    # 百分位（0~1），在有效样本内计算
    rank = z.groupby(panel["trade_date"]).rank(pct=True)
    return z, rank


def composite(panel: pd.DataFrame, method: str = "equal", icw: pd.Series | None = None,
              names: list | None = None) -> pd.DataFrame:
    """合成综合分。method='equal' 等权；'icw' 用训练窗 IC 加权（icw 需与 names 对齐）。"""
    names = names or list(FACTORS.keys())
    zs = {}
    for n in names:
        z, rk = cross_section_zscore(panel, FACTORS[n][0])
        zs[n] = z * FACTORS[n][1]
    Z = pd.DataFrame(zs, index=panel.index)

    if method == "equal":
        score = Z.mean(axis=1, skipna=True)
    elif method == "icw":
        if icw is None:
            raise ValueError("icw 权重未提供")
        wsum = icw.reindex(Z.columns).fillna(0.0)
        if wsum.abs().sum() == 0:
            score = Z.mean(axis=1, skipna=True)
        else:
            score = Z.mul(wsum, axis=1).sum(axis=1, skipna=True) / wsum.abs().sum()
    else:
        raise ValueError(f"未知合成方法: {method}")

    out = panel[["trade_date", "symbol"]].copy().reset_index(drop=True)
    out["score"] = score.to_numpy()
    out["n_valid_factors"] = Z.notna().sum(axis=1).to_numpy()
    # 因子 z 值逐列展平（面板索引与 out 的 RangeIndex 已对齐）
    for c in Z.columns:
        out[f"z_{c}"] = Z[c].to_numpy()
    return out


def compute_ic(comp: pd.DataFrame, fwd: pd.DataFrame, horizons=(1, 5, 10)) -> dict:
    """信息系数：Spearman（分数 vs 前瞻收益），逐日计算后汇总。

    fwd: DataFrame[trade_date, symbol, fwd_ret_h]
    """
    merged = comp.merge(fwd, on=["trade_date", "symbol"], how="inner")
    res = {"n_obs": int(len(merged)),
           "n_dates": int(merged["trade_date"].nunique()),
           "n_symbols": int(merged["symbol"].nunique())}
    for h in horizons:
        col = f"fwd_ret_{h}d"
        if col not in merged.columns:
            continue
        d = merged.dropna(subset=["score", col])
        ics = d.groupby("trade_date").apply(
            lambda g: g["score"].corr(g[col], method="spearman")
            if g[col].nunique() > 1 and len(g) > 5 else np.nan, include_groups=False
        ).dropna()
        res[f"ic_mean_{h}d"] = round(float(ics.mean()), 4) if len(ics) else None
        res[f"ic_std_{h}d"] = round(float(ics.std(ddof=1)), 4) if len(ics) > 1 else None
        res[f"ic_ir_{h}d"] = (round(float(ics.mean() / ics.std(ddof=1)), 4)
                             if len(ics) > 1 and ics.std(ddof=1) > 0 else None)
        res[f"ic_positive_rate_{h}d"] = round(float((ics > 0).mean()), 4) if len(ics) else None
        res[f"ic_t_stat_{h}d"] = (round(float(ics.mean() / (ics.std(ddof=1) / np.sqrt(len(ics)))), 4)
                                  if len(ics) > 1 and ics.std(ddof=1) > 0 else None)
        res[f"ic_n_days_{h}d"] = int(len(ics))
    return res


def quantile_portfolio(comp: pd.DataFrame, fwd: pd.DataFrame, n_groups: int = 5,
                       horizon: int = 5) -> dict:
    """分层组合：按分数分 n 组，看各组前瞻收益均值 + 多空价差。

    这是**描述性**分组统计，不是回测（不含交易成本、不含可交易性约束）。
    """
    col = f"fwd_ret_{horizon}d"
    m = comp.merge(fwd[["trade_date", "symbol", col]], on=["trade_date", "symbol"], how="inner")
    m = m.dropna(subset=["score", col])
    if len(m) == 0:
        return {"note": "无有效样本"}
    m["grp"] = m.groupby("trade_date")["score"].transform(
        lambda s: pd.qcut(s.rank(method="first"), n_groups, labels=range(1, n_groups + 1))
        if s.notna().sum() >= n_groups * 2 else np.nan)
    grp_ret = m.dropna(subset=["grp"]).groupby("grp")[col]
    out = {"n_groups": n_groups, "horizon": horizon, "n_obs": int(len(m))}
    means = grp_ret.mean()
    stds = grp_ret.std(ddof=1)
    counts = grp_ret.count()
    for g in means.index:
        out[f"grp{int(g)}_mean_ret"] = round(float(means[g]), 6)
        out[f"grp{int(g)}_std"] = round(float(stds[g]), 6) if not np.isnan(stds[g]) else None
        out[f"grp{int(g)}_n"] = int(counts[g])
    # 多空：最高组 - 最低组，按每日均值再取均值（更稳健）
    daily_ls = m.dropna(subset=["grp"]).groupby(["trade_date", "grp"])[col].mean().unstack()
    if n_groups in daily_ls.columns and 1 in daily_ls.columns:
        ls = (daily_ls[n_groups] - daily_ls[1]).dropna()
        out["long_short_mean_daily"] = round(float(ls.mean()), 6)
        out["long_short_std_daily"] = round(float(ls.std(ddof=1)), 6)
        out["long_short_ir"] = (round(float(ls.mean() / ls.std(ddof=1)), 4)
                                if ls.std(ddof=1) > 0 else None)
        out["long_short_t_stat"] = (round(float(ls.mean() / (ls.std(ddof=1) / np.sqrt(len(ls)))), 4)
                                    if len(ls) > 1 and ls.std(ddof=1) > 0 else None)
        out["long_short_win_rate"] = round(float((ls > 0).mean()), 4)
        out["long_short_n_days"] = int(len(ls))
    out["monotonic"] = bool(means.values[0] < means.values[-1]) if len(means) > 1 else None
    out["note"] = "描述性分组统计，非回测：未计交易成本、滑点与可交易性约束"
    return out


def factor_ic_series(panel: pd.DataFrame, fwd: pd.DataFrame, horizon: int = 5) -> pd.DataFrame:
    """各单因子对前瞻收益的 IC 序列（用于 IC 加权合成，训练窗内估计）。"""
    col = f"fwd_ret_{horizon}d"
    m = panel.merge(fwd[["trade_date", "symbol", col]], on=["trade_date", "symbol"], how="inner")
    rows = []
    for name, (src, sign, desc) in FACTORS.items():
        d = m.dropna(subset=[src, col])
        ics = d.groupby("trade_date").apply(
            lambda g: g[src].corr(g[col], method="spearman")
            if g[col].nunique() > 1 and len(g) > 5 else np.nan, include_groups=False
        ).dropna()
        rows.append({"factor": name, "desc": desc, "sign": sign,
                     "ic_mean": round(float(ics.mean()), 4) if len(ics) else None,
                     "ic_std": round(float(ics.std(ddof=1)), 4) if len(ics) > 1 else None,
                     "ic_ir": (round(float(ics.mean() / ics.std(ddof=1)), 4)
                               if len(ics) > 1 and ics.std(ddof=1) > 0 else None),
                     "n_days": int(len(ics))})
    return pd.DataFrame(rows)