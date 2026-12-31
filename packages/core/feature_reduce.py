"""特征选择与 PCA。标准化和主成分只在调用方给出的训练窗上拟合。"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


def select_columns(frame: pd.DataFrame, threshold: float = 0.85, min_obs: int = 30) -> list[str]:
    """按方差从高到低贪心保留。与已保留列的绝对相关达到阈值则丢弃。

    观测太少的列不参与。返回的顺序就是保留顺序。
    """
    if threshold <= 0 or threshold > 1:
        raise ValueError("相关阈值须在 (0, 1] 内")
    usable = [c for c in frame.columns if int(frame[c].notna().sum()) >= min_obs]
    if not usable:
        return []
    order = frame[usable].var(ddof=1).sort_values(ascending=False).index.tolist()
    kept: list[str] = []
    for col in order:
        if not np.isfinite(frame[col].var(ddof=1)):
            continue
        if not kept:
            kept.append(col)
            continue
        corr = frame[kept + [col]].corr().abs()
        if bool((corr.loc[col, kept] >= threshold).any()):
            continue
        kept.append(col)
    return kept


@dataclass
class PcaModel:
    """训练窗拟合结果。components 的形状是 (主成分数, 特征数)。"""

    names: list[str]
    mean: np.ndarray
    scale: np.ndarray
    components: np.ndarray
    explained_ratio: np.ndarray
    n_train_rows: int

    @property
    def n_components(self) -> int:
        return int(self.components.shape[0])

    def transform(self, frame: pd.DataFrame) -> np.ndarray:
        """用训练窗的均值和标准差变换。任一特征为空的行，主成分整行为空。"""
        x = frame[self.names].to_numpy(dtype=float)
        scale = np.where(np.isfinite(self.scale) & (self.scale > 0), self.scale, np.nan)
        with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
            z = (x - self.mean) / scale
        scores = z @ self.components.T
        bad = ~np.isfinite(z).all(axis=1)
        scores[bad] = np.nan
        return scores

    def summary(self) -> dict:
        return {
            "n_features": len(self.names),
            "n_components": self.n_components,
            "explained_variance": round(float(self.explained_ratio.sum()), 6),
            "explained_ratio": [round(float(v), 6) for v in self.explained_ratio],
            "n_train_rows": self.n_train_rows,
            "features": list(self.names),
        }


def fit_pca(frame: pd.DataFrame, variance: float = 0.9, min_rows: int = 30) -> PcaModel:
    """在当前表上拟合 PCA。调用方应只传入训练窗，不要把全样本传进来。"""
    if not 0 < variance <= 1:
        raise ValueError("累计解释方差须在 (0, 1] 内")
    names = list(frame.columns)
    x = frame.to_numpy(dtype=float)
    mask = np.isfinite(x).all(axis=1)
    x = x[mask]
    if x.shape[0] < min_rows:
        raise ValueError(f"训练样本 {x.shape[0]} 行，少于 {min_rows}")
    mean = x.mean(axis=0)
    scale = x.std(axis=0, ddof=1)
    good = scale > 1e-8
    if int(good.sum()) < 2:
        raise ValueError("有效特征不足 2 列，无法做 PCA")
    z = (x[:, good] - mean[good]) / scale[good]
    _, singular, vt = np.linalg.svd(z, full_matrices=False)
    energy = singular ** 2
    ratio_good = energy / energy.sum()
    cum = np.cumsum(ratio_good)
    k = int(np.searchsorted(cum, variance) + 1)
    k = max(1, min(k, ratio_good.size))
    components = np.zeros((k, len(names)), dtype=float)
    components[:, good] = vt[:k]
    # 被剔除的零方差列不占解释方差。对外报告的比例按保留列计算。
    return PcaModel(
        names=names,
        mean=mean,
        scale=np.where(good, scale, np.nan),
        components=components,
        explained_ratio=ratio_good[:k],
        n_train_rows=int(x.shape[0]),
    )
