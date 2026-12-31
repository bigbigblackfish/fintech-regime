"""
模型层共享库：市场级特征构建。

原则
----
1. **无前视**：标准化参数只在训练窗内估计，应用到验证/测试窗。
2. **不补值**：缺失即缺失。特征构造只做数学变换与横截面聚合，不做插值。
3. **可复现**：所有随机种子固定，输出附带参数快照。
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

# 宽基指数，用于构造市场级因子
BENCH = {
    "000300.SH": "沪深300",
    "000905.SH": "中证500",
    "000852.SH": "中证1000",
    "000001.SH": "上证指数",
    "399006.SZ": "创业板指",
    "000688.SH": "科创50",
    "000016.SH": "上证50",
    "399001.SZ": "深证成指",
    "399005.SZ": "中小100",
}


@dataclass
class Standardizer:
    """训练窗内拟合的标准化器（均值/标准差），含高斯建模所需的尾部截断。

    clip_sigma：标准化后按 ±N 倍标准差截断。
    必要性：`limit_up_xsec`、`idx_dispersion` 等特征为有界比例量，标准化后仍呈重尾
    （实测 |z| 最大 13.5），直接喂给高斯发射会导致 Baum-Welch 协方差退化到 0 并触发
    divide-by-zero。加 ±4σ 截断后 K=2..6 全部稳定收敛。
    """

    mean: pd.Series
    std: pd.Series
    fitted_on: tuple = ()
    clip_sigma: float = 4.0

    @classmethod
    def fit(cls, df: pd.DataFrame, clip_sigma: float = 4.0) -> "Standardizer":
        mu = df.mean()
        sd = df.std(ddof=1).replace(0.0, np.nan)
        return cls(mean=mu, std=sd, fitted_on=(df.index.min(), df.index.max()),
                   clip_sigma=clip_sigma)

    def transform(self, df: pd.DataFrame) -> pd.DataFrame:
        z = (df - self.mean) / self.std
        return z.clip(-self.clip_sigma, self.clip_sigma)

    def params(self) -> dict:
        return {
            "mean": {k: round(float(v), 6) for k, v in self.mean.items()},
            "std": {k: round(float(v), 6) for k, v in self.std.items()},
            "clip_sigma": self.clip_sigma,
            "fitted_on": [str(x) for x in self.fitted_on],
        }


def build_market_features(raw_dir) -> pd.DataFrame:
    """从原始面板构建市场级特征矩阵。

    特征含义（全部只用当日及之前信息）：
      mkt_ret_1d    沪深300 对数收益
      vol_20d       沪深300 20 日已实现波动率（年化）
      vol_ratio     短期/长期波动比（vol_20d / vol_60d），刻画波动率拐点
      mom_60d       沪深300 60 日动量
      breadth_ma20  站上 MA20 的个股占比（市场宽度）
      adv_dec_ratio 上涨家数 / 下跌家数
      limit_up_xsec 涨停家数占比（情绪极值）
      xs_vol        横截面收益标准差（个股分化度）
      amt_z20       成交额相对 20 日均值的对数 z 分数（量能）
      style_spread  沪深1000 - 沪深300 的 20 日收益差（风格）
      smallcap_spread 中证1000 - 上证50 的 20 日收益差
    """
    panel = pd.read_csv(raw_dir / "index_panel.tsv", sep="\t", parse_dates=["trade_date"])
    amt = pd.read_csv(raw_dir / "index_amount.tsv", sep="\t", parse_dates=["trade_date"])
    br = pd.read_csv(raw_dir / "market_breadth.tsv", sep="\t", parse_dates=["trade_date"])

    wide = panel.pivot(index="trade_date", columns="symbol", values="close").sort_index()
    amt_w = amt.pivot(index="trade_date", columns="symbol", values="amount").sort_index()
    br = br.set_index("trade_date").sort_index()

    feats = pd.DataFrame(index=wide.index)

    def logret(s: pd.Series, n: int = 1) -> pd.Series:
        return np.log(s / s.shift(n))

    hs300 = wide["000300.SH"]
    feats["mkt_ret_1d"] = logret(hs300)
    r60 = logret(hs300, 60)
    feats["mom_60d"] = r60

    # 已实现波动率（年化），仅用历史收益
    r1 = logret(hs300)
    v20 = r1.rolling(20).std(ddof=1) * np.sqrt(252)
    v60 = r1.rolling(60).std(ddof=1) * np.sqrt(252)
    feats["vol_20d"] = v20
    feats["vol_ratio"] = v20 / v60

    # 市场宽度（来自 market_breadth）
    feats["breadth_ma20"] = br["pct_above_ma20"]
    feats["breadth_ma60"] = br["pct_above_ma60"]
    feats["xs_vol"] = br["cross_sec_vol"]
    feats["median_ret_1d"] = br["median_ret_1d"]

    adv = br["n_advancers"].astype(float)
    dec = br["n_decliners"].astype(float)
    feats["adv_dec_ratio"] = np.log((adv + 1.0) / (dec + 1.0))

    n_eq = br["n_equities"].astype(float)
    feats["limit_up_xsec"] = br["n_limit_up"].astype(float) / n_eq
    feats["limit_down_xsec"] = br["n_limit_down"].astype(float) / n_eq

    # 量能：沪深300 成交额对 20 日均值的对数偏离
    a = np.log(amt_w["000300.SH"].replace(0, np.nan))
    feats["amt_z20"] = (a - a.rolling(20).mean()) / a.rolling(20).std(ddof=1)

    # 风格价差
    feats["style_spread"] = logret(wide["000852.SH"], 20) - logret(wide["000300.SH"], 20)
    feats["smallcap_spread"] = logret(wide["000852.SH"], 20) - logret(wide["000016.SH"], 20)

    # 指数间一致性（离散度）：当日各指数收益的标准差
    allr = np.log(wide / wide.shift(1))
    feats["idx_dispersion"] = allr.std(axis=1)

    feats.index.name = "trade_date"
    return feats


def load_benchmark_returns(raw_dir, code: str = "000300.SH") -> pd.Series:
    panel = pd.read_csv(raw_dir / "index_panel.tsv", sep="\t", parse_dates=["trade_date"])
    w = panel.pivot(index="trade_date", columns="symbol", values="close").sort_index()
    return np.log(w[code] / w[code].shift(1))


def transition_stats(states: np.ndarray) -> dict:
    """从状态序列统计真实的状态持续期与切换次数。"""
    s = pd.Series(states)
    changes = (s != s.shift()).cumsum()
    runs = s.groupby(changes).agg(["size", "first"])
    durations = runs["size"]
    return {
        "n_switches": int((durations.size) - 1),
        "mean_duration": float(durations.mean()),
        "median_duration": float(durations.median()),
        "max_duration": int(durations.max()),
        "min_duration": int(durations.min()),
        "run_lengths": durations.tolist(),
    }