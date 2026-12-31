"""四维三状态对角高斯 HMM。

状态数固定为 3。标准化后按 ±4σ 截断，协方差下界 1e-2。
标签按各状态的原始特征均值事后命名，不用牛、熊二字。
样本外标准化只用训练窗，避免把测试窗的均值写进似然。
"""
from __future__ import annotations

import math

import numpy as np

from core.models.single import judge_hmm

MIN_COVAR = 1e-2
N_STATES = 3
FEATURE_NAMES = ("equity_ret", "fx_ret", "spread_diff", "cg_diff")


def align_cross(series: dict[str, list[tuple[str, float]]]) -> list[tuple]:
    """对齐六条序列，产出四个平稳特征。价格非正的日子跳过。"""
    required = ("equity", "fx", "y1", "y5", "copper", "gold")
    if any(key not in series for key in required):
        return []
    maps = {}
    for key in required:
        maps[key] = {}
        for day, value in series[key]:
            if value is None or not math.isfinite(float(value)):
                continue
            maps[key][str(day)[:10]] = float(value)
    days = sorted(set.intersection(*(set(item) for item in maps.values())))
    rows = []
    prev = None
    for day in days:
        cur = {key: maps[key][day] for key in required}
        if prev is not None and min(
            prev["equity"], prev["fx"], prev["copper"], prev["gold"],
            cur["equity"], cur["fx"], cur["copper"], cur["gold"],
        ) > 0:
            equity = math.log(cur["equity"] / prev["equity"])
            fx = math.log(cur["fx"] / prev["fx"])
            spread = (cur["y5"] - cur["y1"]) - (prev["y5"] - prev["y1"])
            cg = math.log((cur["copper"] / cur["gold"]) / (prev["copper"] / prev["gold"]))
            if all(math.isfinite(v) for v in (equity, fx, spread, cg)):
                rows.append((day, equity, fx, spread, cg))
        prev = cur
    return rows


def _standardize(train: np.ndarray, apply_to: np.ndarray) -> np.ndarray:
    center = train.mean(axis=0)
    scale = train.std(axis=0, ddof=0)
    scale = np.where(scale < 1e-8, 1.0, scale)
    out = (apply_to - center) / scale
    return np.clip(out, -4.0, 4.0)


def _log_emit(x: np.ndarray, means: np.ndarray, var: np.ndarray) -> np.ndarray:
    diff = x[:, None, :] - means[None, :, :]
    quad = (diff * diff / var[None, :, :]).sum(axis=2)
    logdet = np.log(2.0 * math.pi * var).sum(axis=1)
    return -0.5 * (logdet[None, :] + quad)


def _forward_backward(log_b: np.ndarray, trans: np.ndarray, start: np.ndarray):
    t, k = log_b.shape
    log_trans = np.log(np.clip(trans, 1e-12, None))
    log_start = np.log(np.clip(start, 1e-12, None))
    log_alpha = np.empty((t, k))
    log_alpha[0] = log_start + log_b[0]
    for i in range(1, t):
        for s in range(k):
            log_alpha[i, s] = log_b[i, s] + np.logaddexp.reduce(log_alpha[i - 1] + log_trans[:, s])
    loglik = float(np.logaddexp.reduce(log_alpha[-1]))
    log_beta = np.zeros((t, k))
    for i in range(t - 2, -1, -1):
        for s in range(k):
            log_beta[i, s] = np.logaddexp.reduce(log_trans[s] + log_b[i + 1] + log_beta[i + 1])
    log_gamma = log_alpha + log_beta - loglik
    log_gamma -= log_gamma.max(axis=1, keepdims=True)
    gamma = np.exp(log_gamma)
    gamma /= np.maximum(gamma.sum(axis=1, keepdims=True), 1e-12)
    xi = np.zeros((k, k))
    for i in range(t - 1):
        for a in range(k):
            for b in range(k):
                xi[a, b] += math.exp(
                    log_alpha[i, a] + log_trans[a, b] + log_b[i + 1, b] + log_beta[i + 1, b] - loglik
                )
    return gamma, xi, loglik


def _viterbi(log_b: np.ndarray, trans: np.ndarray, start: np.ndarray) -> np.ndarray:
    t, k = log_b.shape
    log_trans = np.log(np.clip(trans, 1e-12, None))
    ptr = np.zeros((t, k), dtype=int)
    delta = np.empty((t, k))
    delta[0] = np.log(np.clip(start, 1e-12, None)) + log_b[0]
    for i in range(1, t):
        for s in range(k):
            scores = delta[i - 1] + log_trans[:, s]
            ptr[i, s] = int(np.argmax(scores))
            delta[i, s] = scores[ptr[i, s]] + log_b[i, s]
    states = np.empty(t, dtype=int)
    states[-1] = int(np.argmax(delta[-1]))
    for i in range(t - 2, -1, -1):
        states[i] = ptr[i + 1, states[i + 1]]
    return states


def _init(x: np.ndarray, k: int):
    order = np.argsort(x[:, 0])
    means = []
    t = x.shape[0]
    for i in range(k):
        sl = order[int(i * t / k):int((i + 1) * t / k)]
        if sl.size == 0:
            means.append(x.mean(axis=0))
        else:
            means.append(x[sl].mean(axis=0))
    means = np.vstack(means)
    var = np.maximum(np.var(x, axis=0, ddof=0), MIN_COVAR)
    var = np.tile(var, (k, 1))
    trans = np.full((k, k), 0.05 / (k - 1))
    np.fill_diagonal(trans, 0.95)
    start = np.full(k, 1.0 / k)
    return means, var, trans, start


def fit_diag(x: np.ndarray, n_iter: int = 25, k: int = N_STATES) -> dict | None:
    if x.ndim != 2 or x.shape[0] < k * 10 or x.shape[1] != 4:
        return None
    means, var, trans, start = _init(x, k)
    gamma = None
    loglik = None
    for _ in range(n_iter):
        log_b = _log_emit(x, means, var)
        gamma, xi, loglik = _forward_backward(log_b, trans, start)
        weight = gamma.sum(axis=0) + 1e-12
        means = (gamma[:, :, None] * x[:, None, :]).sum(axis=0) / weight[:, None]
        diff = x[:, None, :] - means[None, :, :]
        var = np.maximum((gamma[:, :, None] * diff * diff).sum(axis=0) / weight[:, None], MIN_COVAR)
        trans = xi / np.maximum(xi.sum(axis=1, keepdims=True), 1e-12)
        start = gamma[0] / max(float(gamma[0].sum()), 1e-12)
        if not np.isfinite(loglik):
            return None
    states = _viterbi(_log_emit(x, means, var), trans, start)
    return {
        "states": states,
        "gamma": gamma,
        "loglik": float(loglik),
        "means": means,
        "var": var,
        "trans": trans,
        "start": start,
    }


def score_sequence(x: np.ndarray, fitted: dict) -> float:
    log_b = _log_emit(x, fitted["means"], fitted["var"])
    _gamma, _xi, loglik = _forward_backward(log_b, fitted["trans"], fitted["start"])
    return float(loglik)


def median_duration(states: np.ndarray) -> float:
    if states.size == 0:
        return 0.0
    lengths = []
    run = 1
    for i in range(1, states.size):
        if states[i] == states[i - 1]:
            run += 1
        else:
            lengths.append(run)
            run = 1
    lengths.append(run)
    return float(np.median(lengths))


def _state_label(raw_means: np.ndarray, used: set[str]) -> str:
    parts = (
        "权益偏强" if raw_means[0] >= 0 else "权益偏弱",
        "美元偏强" if raw_means[1] >= 0 else "美元偏弱",
        "利差走阔" if raw_means[2] >= 0 else "利差走窄",
        "铜金比升" if raw_means[3] >= 0 else "铜金比降",
    )
    label = "·".join(parts)
    base = label
    serial = 2
    while label in used:
        label = f"{base}·{serial}"
        serial += 1
    used.add(label)
    return label


def fit_cross(
    rows: list[tuple],
    *,
    min_overlap: int = 250,
    min_train: int = 250,
    step: int = 126,
    n_iter: int = 25,
) -> dict:
    """rows: (date, equity_ret, fx_ret, spread_diff, cg_diff)。"""
    n = len(rows)
    if n < min_overlap:
        status, note = judge_hmm(None, None, n)
        return {
            "status": "blocked",
            "effectiveness_status": status,
            "effectiveness_note": note,
            "n_overlap": n,
            "daily": [],
        }
    dates = [row[0] for row in rows]
    raw = np.asarray([row[1:] for row in rows], dtype=float)
    full = fit_diag(_standardize(raw, raw), n_iter=n_iter)
    if full is None:
        return {
            "status": "blocked",
            "effectiveness_status": "blocked",
            "effectiveness_note": "三状态拟合没有收敛，未写入结果。",
            "n_overlap": n,
            "daily": [],
        }
    states = full["states"]
    gamma = full["gamma"]
    labels = {}
    used: set[str] = set()
    for state in range(N_STATES):
        mask = states == state
        means = raw[mask].mean(axis=0) if mask.any() else np.zeros(4)
        labels[state] = _state_label(means, used)
    oos_ll = 0.0
    oos_n = 0
    is_ll = 0.0
    is_n = 0
    wf_state = np.full(n, -1, dtype=int)
    wf_post = np.zeros(n, dtype=float)
    cursor = min_train
    while cursor < n:
        end = min(n, cursor + step)
        train = raw[:cursor]
        test = raw[cursor:end]
        fitted = fit_diag(_standardize(train, train), n_iter=n_iter)
        if fitted is not None and test.shape[0] > 0:
            is_ll += fitted["loglik"]
            is_n += cursor
            scaled = _standardize(train, test)
            oos_ll += score_sequence(scaled, fitted)
            oos_n += test.shape[0]
            decoded = _viterbi(_log_emit(scaled, fitted["means"], fitted["var"]), fitted["trans"], fitted["start"])
            post = _forward_backward(_log_emit(scaled, fitted["means"], fitted["var"]), fitted["trans"], fitted["start"])[0]
            wf_state[cursor:end] = decoded
            wf_post[cursor:end] = post.max(axis=1)
        cursor = end
    oos_is = None
    if oos_n > 0 and is_n > 0 and is_ll != 0:
        oos_is = (oos_ll / oos_n) / (is_ll / is_n)
    duration = median_duration(states)
    status, note = judge_hmm(oos_is, duration, n, min_n=min_overlap)
    daily = []
    for i, day in enumerate(dates):
        state = int(states[i])
        daily.append({
            "trade_date": day,
            "hmm_state": state,
            "regime_label": labels[state],
            "posterior": float(gamma[i, state]),
            "wf_state": int(wf_state[i]),
            "wf_posterior": float(wf_post[i]),
            "bench_ret": float(raw[i, 0]),
        })
    return {
        "status": "OK",
        "effectiveness_status": status,
        "effectiveness_note": note,
        "n_overlap": n,
        "oos_is_ratio": oos_is,
        "median_duration_days": duration,
        "loglik": full["loglik"],
        "daily": daily,
        "model_version": "hmm-cross-diag-v1",
    }
