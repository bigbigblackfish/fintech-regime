"""日频特征。窗口不足时保留空值，不把缺失写成 0。

只使用当日及更早的收盘、最高、最低和成交额。滚动窗口的最小样本数等于窗口长度。
"""
from __future__ import annotations

import numpy as np
import pandas as pd

TRADING_DAYS = 252

# 日频宽表覆盖的资产。基金、期货没有行情行，不在这里占位。
DAILY_FEATURE_ASSETS = ("EQUITY", "INDEX", "BOND", "COMMODITY", "FX")

# 赛题点名、本模块实际产出的列。市场级两列由单独函数计算，不在单标的表里。
SYMBOL_FEATURES = (
    "ret_1d",
    "ret_5d",
    "vol_20d",
    "vol_60d",
    "skew_20d",
    "kurt_20d",
    "amplitude_1d",
    "mom_20d",
    "mom_60d",
    "reversal_5d",
    "ma_dev_20",
    "ma_dev_60",
    "breakout_20",
    "trend_slope_20",
    "downside_vol_20d",
    "max_drawdown_60d",
    "liquidity_20d",
)


def _rolling_slope(close: pd.Series, window: int = 20) -> pd.Series:
    """窗口内收盘对时间的斜率。不满窗口或窗口内有空值时为空。"""
    arr = close.to_numpy(dtype=float)
    out = np.full(arr.shape, np.nan)
    if arr.size < window:
        return pd.Series(out, index=close.index)
    x = np.arange(window, dtype=float)
    x = x - x.mean()
    var = float(np.dot(x, x))
    view = np.lib.stride_tricks.sliding_window_view(arr, window)
    slopes = view @ x / var
    ok = np.isfinite(view).all(axis=1)
    slopes = slopes.astype(float)
    slopes[~ok] = np.nan
    out[window - 1:] = slopes
    return pd.Series(out, index=close.index)


def _one_symbol(g: pd.DataFrame) -> pd.DataFrame:
    g = g.sort_values("trade_date")
    close = g["close"].astype(float)
    ret = close.pct_change()
    high = g["high"].astype(float) if "high" in g.columns else pd.Series(np.nan, index=g.index)
    low = g["low"].astype(float) if "low" in g.columns else pd.Series(np.nan, index=g.index)
    amount = g["amount"].astype(float) if "amount" in g.columns else pd.Series(np.nan, index=g.index)
    prev_close = close.shift(1)
    ma20 = close.rolling(20, min_periods=20).mean()
    ma60 = close.rolling(60, min_periods=60).mean()
    # 突破看的是「此前」20 日高点，不含当日，避免把当天自己算进阈值。
    prior_high = close.shift(1).rolling(20, min_periods=20).max()
    amihud = ret.abs() / amount.replace(0, np.nan)
    out = pd.DataFrame({
        "symbol": g["symbol"].values,
        "trade_date": g["trade_date"].values,
        "ret_1d": ret,
        "ret_5d": close.pct_change(5),
        "vol_20d": ret.rolling(20, min_periods=20).std(ddof=1) * np.sqrt(TRADING_DAYS),
        "vol_60d": ret.rolling(60, min_periods=60).std(ddof=1) * np.sqrt(TRADING_DAYS),
        "skew_20d": ret.rolling(20, min_periods=20).skew(),
        "kurt_20d": ret.rolling(20, min_periods=20).kurt(),
        "amplitude_1d": (high - low) / prev_close,
        "mom_20d": close.pct_change(20),
        "mom_60d": close.pct_change(60),
        "reversal_5d": -close.pct_change(5),
        "ma_dev_20": close / ma20 - 1.0,
        "ma_dev_60": close / ma60 - 1.0,
        "breakout_20": (close > prior_high).astype(float).where(prior_high.notna()),
        "trend_slope_20": _rolling_slope(close, 20),
        "downside_vol_20d": ret.clip(upper=0).rolling(20, min_periods=20).std(ddof=1) * np.sqrt(TRADING_DAYS),
        "max_drawdown_60d": (
            (close.rolling(60, min_periods=60).max() - close)
            / close.rolling(60, min_periods=60).max()
        ),
        "liquidity_20d": amihud.rolling(20, min_periods=20).mean(),
    })
    return out


def compute_features(bars: pd.DataFrame) -> pd.DataFrame:
    """按标的计算日频特征。

    bars 需要 symbol、trade_date、close。high、low、amount 缺了时，
    振幅和流动性两列为空，其余列照常计算。
    """
    need = {"symbol", "trade_date", "close"}
    missing = need - set(bars.columns)
    if missing:
        raise ValueError(f"行情缺少列: {sorted(missing)}")
    if bars.empty:
        return pd.DataFrame(columns=["symbol", "trade_date", *SYMBOL_FEATURES])
    parts = [_one_symbol(g) for _, g in bars.groupby("symbol", sort=False)]
    return pd.concat(parts, ignore_index=True)


def covariance_spectral_gap(returns: pd.DataFrame, window: int = 60, min_names: int = 8) -> pd.Series:
    """横截面相关矩阵的谱间隙 (最大特征值 - 次大特征值) / 最大特征值。

    returns 的行是交易日，列是标的。某一天可用样本不足时该日为空。
    """
    dates = list(returns.index)
    out = pd.Series(np.nan, index=returns.index, dtype=float)
    values = returns.to_numpy(dtype=float)
    for i in range(window - 1, len(dates)):
        block = values[i - window + 1: i + 1]
        good = np.isfinite(block).all(axis=0)
        block = block[:, good]
        if block.shape[1] < min_names:
            continue
        # 列内标准化后再求相关，避免量纲把第一特征值撑大。
        std = block.std(axis=0, ddof=1)
        keep = std > 0
        block = block[:, keep]
        std = std[keep]
        if block.shape[1] < min_names:
            continue
        z = (block - block.mean(axis=0)) / std
        corr = np.corrcoef(z, rowvar=False)
        if not np.isfinite(corr).all():
            continue
        ev = np.linalg.eigvalsh(corr)
        ev = np.sort(ev)[::-1]
        if ev[0] <= 0:
            continue
        out.iloc[i] = float((ev[0] - ev[1]) / ev[0])
    return out


def risk_appetite(breadth_ma20_pct: pd.Series) -> pd.Series:
    """风险偏好用「站上 20 日均线的个股占比」。输入是百分数，输出是 0 到 1。"""
    s = pd.to_numeric(breadth_ma20_pct, errors="coerce")
    return (s / 100.0).where(s.notna())
