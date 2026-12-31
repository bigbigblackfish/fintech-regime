"""
模型一：Gaussian HMM 市场状态识别。

这是一个**真实的隐马尔可夫模型**（高斯观测、连续隐状态、前向-后向 + Baum-Welch），
与 `ads.regime_verdict` 中已有的规则基线 `seed-baseline-v0` 严格区分：
- 规则基线：对特征做阈值判断，不含任何概率推断与状态转移结构。
- 本模型：估计发射参数、转移矩阵、初始分布，用 Viterbi 解码最可能状态路径。

状态数选择：对 K=2..6 在训练窗内拟合，用 BIC 选最优，不用 BIC 的结果再回头挑参数。
状态命名：按各状态在训练窗内的 平均收益 / 平均波动 二维定位，赋语义标签（牛市/熊市/高波动震荡/低波动震荡）。
标签是**事后解释**，不参与拟合，因此不会污染模型。
"""
from __future__ import annotations

import json
import warnings
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from hmmlearn.hmm import GaussianHMM
from sklearn.exceptions import ConvergenceWarning

from feature_build import Standardizer

warnings.filterwarnings("ignore", category=ConvergenceWarning)

RANDOM_STATE = 20260930
# 协方差下界：防止某状态样本过少/退化时方差趋零导致的数值爆炸
MIN_COVAR = 1e-2


@dataclass
class HMMFitResult:
    model: GaussianHMM
    k: int
    bic: float
    aic: float
    loglik: float
    scaler: Standardizer
    feature_names: list
    candidate_scores: list = field(default_factory=list)

    def params(self) -> dict:
        m = self.model
        return {
            "n_states": int(m.n_components),
            "covariance_type": str(m.covariance_type),
            "init_matrix": np.round(m.startprob_, 6).tolist(),
            "trans_matrix": np.round(m.transmat_, 6).tolist(),
            "means": np.round(m.means_, 6).tolist(),
            "covars": np.round(m.covars_, 8).tolist(),
            "n_features": int(m.n_features),
            "bic": round(self.bic, 4),
            "aic": round(self.aic, 4),
            "loglik": round(self.loglik, 4),
            "candidate_scores": self.candidate_scores,
            "feature_names": self.feature_names,
            "random_state": RANDOM_STATE,
        }


def select_k(X: np.ndarray, k_range=range(2, 7), n_init=8, random_state=RANDOM_STATE):
    """在训练窗内按 BIC 选择状态数。

    对每个 K 做 n_init 次随机初始化取最优对数似然，再按 BIC 比较。
    返回 (最优 K 的重拟合结果, 全部候选评分)。评分表按 BIC 升序。
    """
    n_samples, n_features = X.shape
    scores = []
    for k in k_range:
        best_ll, best_model = -np.inf, None
        n_ok = 0
        for i in range(n_init):
            m = GaussianHMM(
                n_components=k, covariance_type="diag", n_iter=400,
                tol=1e-4, random_state=random_state + i, init_params="stmc", params="stmc",
                min_covar=MIN_COVAR,
            )
            try:
                m.fit(X)
            except Exception:
                continue
            n_ok += 1
            ll = float(m.score(X))
            if ll > best_ll:
                best_ll, best_model = ll, m
        if best_model is None:
            continue
        # 自由参数：初始分布 (k-1) + 转移矩阵 k(k-1) + 发射均值 k·d + 对角协方差 k·d
        n_params = (k - 1) + k * (k - 1) + k * n_features + k * n_features
        bic = -2 * best_ll + n_params * np.log(n_samples)
        aic = -2 * best_ll + 2 * n_params
        scores.append({"k": k, "loglik": round(best_ll, 4), "aic": round(aic, 2),
                       "bic": round(bic, 2), "n_init_ok": n_ok})

    if not scores:
        raise RuntimeError("所有 K 的 HMM 拟合均失败")

    scores.sort(key=lambda x: x["bic"])
    k_star = scores[0]["k"]

    m = GaussianHMM(n_components=k_star, covariance_type="diag", n_iter=400, tol=1e-4,
                    random_state=random_state, init_params="stmc", params="stmc",
                    min_covar=MIN_COVAR)
    m.fit(X)

    return HMMFitResult(
        model=m, k=k_star,
        bic=scores[0]["bic"], aic=scores[0]["aic"], loglik=float(m.score(X)),
        scaler=None, feature_names=[], candidate_scores=scores,
    )


def label_states(model: GaussianHMM, scaler, feature_names: list,
                 raw_train: pd.DataFrame) -> dict:
    """按训练窗内各状态的 平均收益 / 平均波动 定位，赋语义标签。

    注意：HMM 拟合在标准化空间进行，因此 model.means_ 是 z 值（可为负）。
    为避免把 z 值误读为收益率，这里反标准化回**原始单位**再计算与展示。
    标签仅用于事后解释，不参与拟合。
    """
    ir, iv = feature_names.index("mkt_ret_1d"), feature_names.index("vol_20d")
    mu = np.array([scaler.mean[f] for f in feature_names], dtype=float)
    sd = np.array([scaler.std[f] for f in feature_names], dtype=float)

    # hmmlearn 对 diag 也可能返回 (k, d, d)；统一压成 (k, d) 的方差向量
    cov = np.asarray(model.covars_, dtype=float)
    if cov.ndim == 3:
        cov = np.stack([np.diag(c) if c.shape[0] == c.shape[1] else c
                        for c in cov], axis=0)
    cov = np.atleast_2d(cov)                       # (k, d)

    raw_means = model.means_ * sd + mu             # 反标准化
    raw_vars = np.square(cov) * np.square(sd)      # Var(a*Z+b) = a^2 Var(Z)
    r = raw_means[:, ir]
    v = np.sqrt(np.clip(raw_vars[:, iv], 0.0, None))   # 原始单位的波动

    r_mid = float(np.median(r))
    v_mid = float(np.median(v))

    names, colors = {}, {}
    for k in range(model.n_components):
        ret_pos = "up" if r[k] > r_mid else "down"
        vol_pos = "high" if v[k] > v_mid else "low"
        names[k] = {"up_high": "牛市-高波动", "up_low": "牛市-低波动",
                    "down_high": "熊市-高波动", "down_low": "熊市-低波动"}[f"{ret_pos}_{vol_pos}"]
        colors[k] = {"up_high": "#d62728", "up_low": "#ff9896",
                     "down_high": "#8c564b", "down_low": "#c49c94"}[f"{ret_pos}_{vol_pos}"]
    return {"names": names, "colors": colors,
            "state_mean_daily_ret": {int(k): round(float(r[k]), 6) for k in range(model.n_components)},
            "state_mean_ann_vol": {int(k): round(float(v[k] * np.sqrt(252)), 6)
                                   for k in range(model.n_components)},
            "unit": "原始单位（日均对数收益 / 年化波动），已由 z 空间反标准化",
            "median_ret_threshold": round(r_mid, 6),
            "median_vol_threshold": round(v_mid, 6)}


def persistence_profile(model: GaussianHMM, dec: np.ndarray) -> dict:
    """状态持续期画像 —— 判断 K 是否过大（状态只持续 1-2 天即非"状态"而是噪声聚类）。"""
    tm = model.transmat_
    exp_dur = {int(i): round(float(1.0 / max(1e-9, 1.0 - tm[i, i])), 2)
               for i in range(model.n_components)}
    s = pd.Series(dec)
    runs = s.groupby((s != s.shift()).cumsum()).size()
    return {"theoretical_expected_duration": exp_dur,
            "empirical_mean_duration": round(float(runs.mean()), 2),
            "empirical_median_duration": float(runs.median()),
            "empirical_min_duration": int(runs.min()),
            "n_switches": int(len(runs) - 1),
            "states_shorter_than_5d": int((runs < 5).sum()),
            "verdict": ("持续期合理" if runs.median() >= 5 else
                        "持续期过短：K 可能过大，状态在拟合日度噪声而非持续行情")}


def walk_forward(df_std: pd.DataFrame, k: int, n_features: list,
                 refit_every: int = 126, min_train: int = 252,
                 random_state=RANDOM_STATE):
    """扩展窗 walk-forward：每 refit_every 交易日重拟合一次，在其后区间做样本外预测。

    返回逐日样本外结果：解码状态、后验概率、样本外对数似然。
    """
    idx = df_std.index
    n = len(idx)
    oos_state = np.full(n, -1, dtype=int)
    oos_conf = np.full(n, np.nan)
    oos_ll = np.full(n, np.nan)
    fold_log = []

    first_test = min_train
    starts = list(range(first_test, n, refit_every))
    for si, s in enumerate(starts):
        e = starts[si + 1] if si + 1 < len(starts) else n
        tr = df_std.iloc[:s]
        te = df_std.iloc[s:e]
        if len(te) == 0:
            continue
        Xtr = tr[n_features].to_numpy()
        Xte = te[n_features].to_numpy()
        m = GaussianHMM(n_components=k, covariance_type="diag", n_iter=300, tol=1e-4,
                        random_state=random_state, init_params="stmc", params="stmc",
                        min_covar=MIN_COVAR)
        try:
            m.fit(Xtr)
        except Exception as ex:
            fold_log.append({"train_end": str(idx[s - 1].date()), "test": [str(idx[s].date()), str(idx[e - 1].date())],
                             "status": "FIT_FAILED", "error": str(ex)[:200]})
            continue
        post = m.predict_proba(Xte)
        oos_state[s:e] = post.argmax(axis=1)
        oos_conf[s:e] = post.max(axis=1)
        oos_ll[s:e] = m.score_samples(Xte)[0]   # 返回 (loglik, posterior)，取标量对数似然
        fold_log.append({
            "train_start": str(idx[0].date()), "train_end": str(idx[s - 1].date()),
            "test_start": str(idx[s].date()), "test_end": str(idx[e - 1].date()),
            "n_train": int(s), "n_test": int(e - s),
            "oos_loglik": round(float(m.score(Xte)), 4),
            "oos_loglik_per_sample": round(float(m.score(Xte)) / len(Xte), 6),
            "status": "OK",
        })

    return pd.DataFrame({"trade_date": idx, "wf_state": oos_state,
                         "wf_conf": oos_conf, "wf_loglik": oos_ll}), fold_log