"""
模型二：PELT 变点检测。

用 ruptures 的 PELT（Pruned Exact Linear Time）在市场级序列上做精确分段，
惩罚项按 BIC 准则自动定 penalty。

与 HMM 的分工：
- HMM 是**隐状态**模型：假设存在 K 个持续状态，状态内分布恒定，输出为每日状态概率。
- PELT 是**变点**模型：不假设状态数，直接在时间轴上找分布显著变化的位置。
两者互补：PELT 给出的变点，可用于检验 HMM 的状态切换是否与真实分布突变对齐。

成本函数：l2（均值漂移）与 rbf（均值+方差漂移）两种，分别在滚动波动率与市场收益上试算。
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
import ruptures as rpt


@dataclass
class ChangepointResult:
    breakpoints: list
    segments: list
    n_bkps: int
    penalty: float
    model: str
    cost: float
    series: str


def detect(signal: np.ndarray, model: str = "rbf", pen: float | None = None,
           min_size: int = 10, jump: int = 5) -> ChangepointResult:
    """PELT 变点检测。signal 为一维序列（已按日期升序）。"""
    x = np.asarray(signal, dtype=float).reshape(-1, 1)
    x = x[~np.isnan(x)]
    n = len(x)
    if n < 4 * min_size:
        return ChangepointResult([], [], 0, pen or 0.0, model, np.nan, "")

    algo = rpt.Pelt(model=model, min_size=min_size, jump=jump)
    algo.fit(x)
    if pen is None:
        # BIC 准则的 penalty：样本量 × 特征维度 × log(n)
        pen_value = 3.0 * np.log(n)
    else:
        pen_value = pen
    bkps = algo.predict(pen=pen_value)

    segs = []
    prev = 0
    for b in bkps:
        if b >= n:
            break
        seg = x[prev:b].ravel()
        segs.append({
            "start_idx": int(prev), "end_idx": int(b),
            "n": int(b - prev),
            "mean": float(np.mean(seg)), "std": float(np.std(seg, ddof=1)),
        })
        prev = b
    if prev < n:
        seg = x[prev:n].ravel()
        segs.append({"start_idx": int(prev), "end_idx": int(n),
                     "n": int(n - prev), "mean": float(np.mean(seg)),
                     "std": float(np.std(seg, ddof=1))})

    cost = float(algo.cost.sum_of_costs(bkps))
    return ChangepointResult(
        breakpoints=[int(b) for b in bkps if b < n],
        segments=segs, n_bkps=len([b for b in bkps if b < n]),
        penalty=pen_value, model=model, cost=cost,
        series="",
    )


def sweep_penalty(signal: np.ndarray, model: str = "rbf",
                  penalties=(5, 8, 12, 16, 20, 25, 30, 40, 50),
                  min_size: int = 10) -> list:
    """penalty 敏感性扫描 —— 变点检测没有 BIC 这种唯一答案，必须看结论对惩罚的稳健性。"""
    out = []
    x = np.asarray(signal, dtype=float).reshape(-1, 1)
    x = x[~np.isnan(x)]
    for p in penalties:
        algo = rpt.Pelt(model=model, min_size=min_size, jump=5)
        algo.fit(x)
        bkps = [int(b) for b in algo.predict(pen=float(p)) if b < len(x)]
        out.append({"penalty": p, "n_bkps": len(bkps),
                    "cost": round(float(algo.cost.sum_of_costs([b for b in bkps] + [len(x)])), 4),
                    "bkps": bkps})
    return out


def segment_report(res: ChangepointResult, dates: pd.DatetimeIndex) -> pd.DataFrame:
    """把分段结果整理成带日期与年化波动的表格。"""
    rows = []
    for i, s in enumerate(res.segments):
        d0 = dates[s["start_idx"]] if s["start_idx"] < len(dates) else None
        d1 = dates[min(s["end_idx"], len(dates)) - 1] if s["end_idx"] <= len(dates) else None
        rows.append({
            "segment_id": i + 1,
            "start_date": str(d0.date()) if d0 is not None else None,
            "end_date": str(d1.date()) if d1 is not None else None,
            "n_days": s["n"],
            "mean": round(s["mean"], 6),
            "ann_vol": round(s["std"] * np.sqrt(252), 6),
            "is_changepoint_start": i > 0,
        })
    return pd.DataFrame(rows)


def hmm_alignment(hmm_states: np.ndarray, dates: pd.DatetimeIndex,
                  bkp_dates, tol: int = 3) -> dict:
    """检验 HMM 状态切换是否与 PELT 变点对齐。

    参数
    ----
    hmm_states : 与 `dates` 等长的状态序列（同一特征面板）
    dates      : HMM 的日期轴
    bkp_dates  : PELT 变点的**日期**（而非索引），内部与 `dates` 取交集后再比对
    tol        : 命中容差（交易日）

    返回命中率与平均距离 —— 这是**对齐程度的描述性统计**，不宣称因果或显著性。
    """
    if len(hmm_states) != len(dates):
        return {"n_switches": None, "n_bkps": len(bkp_dates), "match_rate": None,
                "note": f"长度不一致: states={len(hmm_states)} vs dates={len(dates)}，未计算"}
    s = pd.Series(np.asarray(hmm_states), index=pd.DatetimeIndex(dates))
    switches = s.index[s != s.shift()].tolist()
    axis = pd.DatetimeIndex(dates)
    b = pd.DatetimeIndex(sorted(set(pd.DatetimeIndex(bkp_dates)).intersection(axis)))
    if not switches or len(b) == 0:
        return {"n_switches": int(len(switches)), "n_bkps": int(len(b)),
                "matched_within_tol": 0, "match_rate": None,
                "mean_distance_days": None, "tol_days": tol,
                "note": "变点与 HMM 日期轴无交集，未计算命中率"}
    d = pd.DatetimeIndex(switches)
    dist = np.abs(d.values[:, None] - b.values[None, :]).astype("timedelta64[D]").astype(int)
    best = dist.min(axis=1)
    return {
        "n_switches": int(len(switches)),
        "n_bkps": int(len(b)),
        "tol_days": int(tol),
        "matched_within_tol": int((best <= tol).sum()),
        "match_rate": round(float((best <= tol).mean()), 4),
        "mean_distance_days": round(float(best.mean()), 2),
        "min_distance_days": int(best.min()),
        "note": "描述性对齐统计，非因果或显著性检验",
    }