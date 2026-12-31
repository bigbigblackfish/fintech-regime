"""两状态高斯马尔可夫切换。

`two_state_markov` 只接受正的价格水平，观测是对数收益。
`two_state_on_values` 直接以给定序列为观测，允许负数，不取对数。
利差一阶差分必须走后者。
"""
from __future__ import annotations

import numpy as np


def _log_gauss(x, mu, var):
    return -0.5 * (np.log(2.0 * np.pi * var) + (x - mu) ** 2 / var)


def _smooth(log_emit, trans):
    t, k = log_emit.shape
    log_trans = np.log(np.clip(trans, 1e-12, None))
    log_alpha = np.empty((t, k))
    log_alpha[0] = np.log(0.5) + log_emit[0]
    for i in range(1, t):
        for s in range(k):
            log_alpha[i, s] = log_emit[i, s] + np.logaddexp(
                log_alpha[i - 1, 0] + log_trans[0, s],
                log_alpha[i - 1, 1] + log_trans[1, s],
            )
    log_beta = np.zeros((t, k))
    for i in range(t - 2, -1, -1):
        for s in range(k):
            log_beta[i, s] = np.logaddexp(
                log_trans[s, 0] + log_emit[i + 1, 0] + log_beta[i + 1, 0],
                log_trans[s, 1] + log_emit[i + 1, 1] + log_beta[i + 1, 1],
            )
    log_norm = np.logaddexp(log_alpha[-1, 0], log_alpha[-1, 1])
    log_gamma = log_alpha + log_beta - log_norm
    log_gamma -= log_gamma.max(axis=1, keepdims=True)
    gamma = np.exp(log_gamma)
    gamma /= np.maximum(gamma.sum(axis=1, keepdims=True), 1e-12)
    xi_sum = np.zeros((k, k))
    for i in range(t - 1):
        for a in range(k):
            for b in range(k):
                xi_sum[a, b] += np.exp(
                    log_alpha[i, a] + log_trans[a, b] + log_emit[i + 1, b]
                    + log_beta[i + 1, b] - log_norm
                )
    return gamma, xi_sum


def _two_state(x: np.ndarray, n_iter: int) -> dict | None:
    if x.size < 5:
        return None
    med = np.median(x)
    low = x[x <= med]
    high = x[x > med]
    if low.size < 5 or high.size < 5:
        return None
    mu = np.array([low.mean(), high.mean()], dtype=float)
    var = np.maximum(np.array([low.var(), high.var()], dtype=float), 1e-12)
    trans = np.array([[0.95, 0.05], [0.05, 0.95]], dtype=float)
    for _ in range(n_iter):
        log_emit = np.column_stack([_log_gauss(x, mu[k], var[k]) for k in (0, 1)])
        gamma, xi_sum = _smooth(log_emit, trans)
        weight = gamma.sum(axis=0) + 1e-12
        mu = (gamma * x[:, None]).sum(axis=0) / weight
        var = np.maximum((gamma * (x[:, None] - mu) ** 2).sum(axis=0) / weight, 1e-12)
        trans = xi_sum / np.maximum(xi_sum.sum(axis=1, keepdims=True), 1e-12)
    order = np.argsort(mu)
    mu = mu[order]
    gamma = gamma[:, order]
    post = gamma[-1]
    if mu[1] - mu[0] < 1e-8:
        return None
    return {
        "mu_low": float(mu[0]),
        "mu_high": float(mu[1]),
        "post_low": float(post[0]),
        "post_high": float(post[1]),
        "n": int(x.size),
    }


def two_state_markov(levels, n_iter: int = 25):
    """两状态高斯马尔可夫切换。返回低均值状态与高均值状态的最新后验。"""
    arr = np.asarray(list(levels), dtype=float)
    arr = arr[np.isfinite(arr) & (arr > 0)]
    if arr.size < 61:
        return None
    return _two_state(np.diff(np.log(arr)), n_iter)


def two_state_on_values(values, n_iter: int = 25, min_n: int = 60):
    """对已经构造好的观测做两状态切换。不取对数，允许负值。"""
    arr = np.asarray(list(values), dtype=float)
    arr = arr[np.isfinite(arr)]
    if arr.size < min_n:
        return None
    return _two_state(arr, n_iter)
