"""市场序列的稳健异常检测。用中位数和绝对离差，不假设正态分布。"""
from __future__ import annotations

import numpy as np
import pandas as pd

# 正态近似下，MAD 换成标准差要乘这个常数。
_MAD_SCALE = 0.67448975


def robust_scores(values: pd.Series, z_cut: float = 3.5) -> pd.DataFrame:
    """返回与输入等长的分数和是否异常。空值不算异常。"""
    x = pd.to_numeric(values, errors="coerce").to_numpy(dtype=float)
    finite = x[np.isfinite(x)]
    score = np.full(x.shape, np.nan)
    flag = np.zeros(x.shape, dtype=bool)
    if finite.size < 8:
        return pd.DataFrame({"score": score, "is_anomaly": flag}, index=values.index)
    med = float(np.median(finite))
    mad = float(np.median(np.abs(finite - med)))
    if mad == 0.0:
        # 大多数点相同，离中位数的点就是异常，不能因为离差为 0 就全部放过。
        score[np.isfinite(x) & (x == med)] = 0.0
        score[np.isfinite(x) & (x != med)] = np.inf
        flag = np.isfinite(x) & (x != med)
        return pd.DataFrame({"score": score, "is_anomaly": flag}, index=values.index)
    z = _MAD_SCALE * (x - med) / mad
    score = z
    flag = np.isfinite(z) & (np.abs(z) >= z_cut)
    return pd.DataFrame({"score": score, "is_anomaly": flag}, index=values.index)
