"""用当前库里的行情计算特征、状态和打分。

不读取模型调度，也不覆盖已经写入的同版本结果。
缺哪一类结果，就只补哪一类。
"""
from __future__ import annotations

import json
import math
import threading
from datetime import datetime

import numpy as np

from core.ch_client import build_client

CH = build_client("dws")
_LOCK = threading.Lock()
_JOB: "Job | None" = None

_FEATURE_SYMBOLS = (
    "000300.SH", "000001.SH", "600519.SH", "000001.SZ",
    "JY:110253785", "JY:600020005", "JY:600020009",
    "JY:1330025173", "JY:1085340045", "JY:1030120001",
)
_BENCH = ("000300.SH", "000001.SH", "000016.SH", "600519.SH", "000001.SZ")
_HMM = "hmm-gauss-diag-v2"
_RULE = "regime-rule-v1"
_PELT = "pelt-l2-v1"
_FACTOR = "xs-factor-v1"


def snapshot() -> dict:
    with _LOCK:
        if _JOB is None:
            return {
                "status": "idle",
                "percent": 0,
                "message": "尚未开始。计算只读取当前库，并跳过已经有结果的版本。",
                "steps": [_public_plan(item) for item in _PLAN],
            }
        return _JOB.public()


def start() -> dict | None:
    global _JOB
    with _LOCK:
        if _JOB is not None and _JOB.status == "running":
            return None
        _JOB = Job()
        job = _JOB
    threading.Thread(target=job.run, name="demo-model", daemon=True).start()
    return job.public()


class Step:
    def __init__(self, step_id: str, title: str, explain: str, fn):
        self.id = step_id
        self.title = title
        self.explain = explain
        self.fn = fn
        self.state = "pending"
        self.progress = 0
        self.note = ""

    def public(self) -> dict:
        return {
            "id": self.id, "title": self.title, "explain": self.explain,
            "state": self.state, "progress": self.progress, "note": self.note,
        }


class Job:
    def __init__(self):
        self.status = "running"
        self.percent = 0
        self.message = "正在用当前库里的行情计算"
        self.started_at = _now()
        self.finished_at = ""
        self.steps = [Step(i, t, e, f) for i, t, e, f in _PLAN]

    def public(self) -> dict:
        done = sum(1 for s in self.steps if s.state in {"done", "skipped", "error"})
        percent = 0
        if self.steps:
            percent = int(done * 100 / len(self.steps))
            running = next((s for s in self.steps if s.state == "running"), None)
            if running is not None:
                percent = min(99, percent + int(running.progress / len(self.steps)))
        return {
            "status": self.status,
            "percent": 100 if self.status in {"done", "partial"} else percent,
            "message": self.message,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "steps": [s.public() for s in self.steps],
        }

    def run(self) -> None:
        for step in self.steps:
            step.state = "running"
            step.progress = 8
            try:
                step.fn(step)
            except Exception as exc:  # noqa: BLE001
                step.state = "error"
                step.progress = 100
                step.note = str(exc)[:500]
            if step.state == "running":
                step.state = "done"
                step.progress = 100
        failed = any(s.state == "error" for s in self.steps)
        self.status = "partial" if failed else "done"
        self.percent = 100
        self.finished_at = _now()
        self.message = "有步骤未完成，已写出的结果都保留" if failed else "模型计算完成，已有同版本结果未覆盖"


def _public_plan(item) -> dict:
    step_id, title, explain, _fn = item
    return {
        "id": step_id, "title": title, "explain": explain,
        "state": "pending", "progress": 0, "note": "",
    }


def _now() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _scalar(sql: str, params: dict | None = None) -> int:
    rows = CH.query(sql, parameters=params or {}).result_rows
    if not rows:
        return 0
    return int(rows[0][0] or 0)


def _q(value: str) -> str:
    return "'" + str(value).replace("\\", "\\\\").replace("'", "\\'") + "'"


def _lit(value) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return "0"
        return repr(float(value))
    text = str(value).replace("\\", "\\\\").replace("'", "\\'")
    return "'" + text + "'"


def _insert(table: str, columns: list[str], rows: list[tuple], step: Step, label: str) -> None:
    if not rows:
        return
    col_sql = ", ".join(columns)
    wrote = 0
    for i in range(0, len(rows), 400):
        chunk = rows[i:i + 400]
        values = ",".join("(" + ",".join(_lit(v) for v in row) + ")" for row in chunk)
        CH.command(f"INSERT INTO {table} ({col_sql}) VALUES {values}")
        wrote += len(chunk)
        step.progress = min(96, 15 + int(80 * wrote / len(rows)))
        step.note = f"{label}已写入 {wrote} 行"


def _closes(symbol: str) -> list[tuple[str, float]]:
    rows = CH.query(
        "SELECT toString(trade_date), close FROM dwd.bar_daily "
        "WHERE symbol = %(s)s AND close > 0 ORDER BY trade_date",
        parameters={"s": symbol},
    ).result_rows
    out = []
    seen = set()
    for day, close in rows:
        key = str(day)
        if key in seen:
            continue
        seen.add(key)
        out.append((key, float(close)))
    return out


def _std(values: list[float]) -> float:
    n = len(values)
    if n < 2:
        return 0.0
    mu = sum(values) / n
    var = sum((v - mu) ** 2 for v in values) / (n - 1)
    return math.sqrt(var) if var > 0 else 0.0


def step_features(step: Step) -> None:
    lit = ",".join(_q(s) for s in _FEATURE_SYMBOLS)
    have_rows = CH.query(
        "SELECT symbol, count() FROM dws.daily_features "
        f"WHERE symbol IN ({lit}) GROUP BY symbol"
    ).result_rows
    have = {str(r[0]) for r in have_rows if int(r[1] or 0) > 0}
    rows: list[tuple] = []
    missing_bars = []
    wrote_symbols = []
    for symbol in _FEATURE_SYMBOLS:
        if symbol in have:
            continue
        series = _closes(symbol)
        if len(series) < 61:
            missing_bars.append(symbol)
            continue
        closes = [v for _d, v in series]
        dates = [d for d, _v in series]
        built = _feature_rows(symbol, dates, closes)
        if built:
            wrote_symbols.append(symbol)
            rows.extend(built)
        step.progress = min(70, 10 + int(60 * len(wrote_symbols) / max(len(_FEATURE_SYMBOLS), 1)))
    _insert(
        "dws.daily_features",
        ["trade_date", "symbol", "ret_1d", "ret_5d", "vol_20d", "vol_60d",
         "mom_20d", "mom_60d", "ma_dev_20", "ma_dev_60", "downside_vol_20d",
         "max_drawdown_60d", "feature_version", "available_at"],
        rows, step, "日频特征",
    )
    kept = "、".join(sorted(have)) or "无"
    added = "、".join(wrote_symbols) or "无"
    lacking = "、".join(missing_bars) or "无"
    step.note = f"新计算 {added}，共 {len(rows)} 行。已有特征跳过：{kept}。库内样本不足未写：{lacking}。"
    step.progress = 100
    if rows:
        step.state = "done"
    elif have:
        step.state = "skipped"
    else:
        step.state = "error"
        step.note = "页面要用的标的在行情表里都不足 61 个交易日，特征未写入。"


def _feature_rows(symbol: str, dates: list[str], closes: list[float]) -> list[tuple]:
    out = []
    rets = [0.0]
    for i in range(1, len(closes)):
        rets.append(closes[i] / closes[i - 1] - 1.0)
    for i in range(60, len(closes)):
        win20 = rets[i - 19:i + 1]
        win60 = rets[i - 59:i + 1]
        down = [v for v in win20 if v < 0]
        peak = max(closes[i - 59:i + 1])
        ma20 = sum(closes[i - 19:i + 1]) / 20
        ma60 = sum(closes[i - 59:i + 1]) / 60
        out.append((
            dates[i], symbol, rets[i], closes[i] / closes[i - 5] - 1.0,
            _std(win20) * math.sqrt(252), _std(win60) * math.sqrt(252),
            closes[i] / closes[i - 20] - 1.0, closes[i] / closes[i - 60] - 1.0,
            closes[i] / ma20 - 1.0, closes[i] / ma60 - 1.0,
            _std(down) * math.sqrt(252) if len(down) >= 2 else 0.0,
            closes[i] / peak - 1.0 if peak else 0.0,
            "real-feat-v1", f"{dates[i]} 15:00:00",
        ))
    return out


def step_hmm(step: Step) -> None:
    have = _scalar(
        "SELECT count() FROM ads.regime_hmm WHERE model_version = %(v)s",
        {"v": _HMM},
    )
    if have:
        step.state = "skipped"
        step.progress = 100
        step.note = f"{_HMM} 已有 {have} 行，保留原结果，不重拟合。"
        return
    symbol, series = _benchmark()
    if series is None:
        raise RuntimeError("库里没有足够长的指数或个股收盘，无法拟合状态")
    dates, rets, vols = _ret_vol(series)
    if len(rets) < 80:
        raise RuntimeError(f"{symbol} 有效收益不足 80 日")
    step.note = f"正在用 {symbol} 的日收益和 20 日波动拟合三状态对角高斯 HMM"
    step.progress = 40
    states, labels, posterior = _fit_hmm(rets, vols)
    rows = []
    for i, day in enumerate(dates):
        rows.append((
            day, _HMM, 1, int(states[i]), labels[int(states[i])], float(posterior[i]),
            -1, -1.0, float(rets[i]), f"{day} 15:00:00",
        ))
    _insert(
        "ads.regime_hmm",
        ["trade_date", "model_version", "ema_span", "hmm_state", "regime_label",
         "posterior", "wf_state", "wf_posterior", "bench_ret", "available_at"],
        rows, step, "HMM",
    )
    last = labels[int(states[-1])]
    step.note = (
        f"用 {symbol} 共 {len(rows)} 个交易日拟合 {_HMM}。"
        f"最近一日为 {dates[-1]} {last}，后验 {posterior[-1]:.3f}。已有版本未覆盖。"
    )
    step.progress = 100


def step_rule(step: Step) -> None:
    have = _scalar(
        "SELECT count() FROM ads.regime_verdict WHERE model_version = %(v)s",
        {"v": _RULE},
    )
    if have:
        step.state = "skipped"
        step.progress = 100
        step.note = f"{_RULE} 已有 {have} 行，未覆盖。"
        return
    symbol, series = _benchmark()
    if series is None:
        raise RuntimeError("库里没有足够长的收盘序列，规则基线未写")
    cp_days = _changepoint_days()
    dates = [d for d, _v in series]
    closes = [v for _d, v in series]
    rows = []
    prev = ""
    run = 0
    for i in range(20, len(closes)):
        r20 = closes[i] / closes[i - 20] - 1.0
        vol = _std([closes[j] / closes[j - 1] - 1.0 for j in range(i - 19, i + 1)]) * math.sqrt(252)
        if vol >= 0.35 and r20 < -0.06:
            regime = "STRESS"
        elif r20 >= 0.03:
            regime = "BULL"
        elif r20 <= -0.03:
            regime = "BEAR"
        else:
            regime = "RANGE"
        run = run + 1 if regime == prev else 1
        prev = regime
        day = dates[i]
        attrs = json.dumps(
            [{"name": "20日收益", "value": round(r20, 4)}, {"name": "20日波动", "value": round(vol, 4)}],
            ensure_ascii=False,
        )
        rows.append((
            day, regime, 0.7 if regime != "RANGE" else 0.55, 0.15, run,
            1 if day in cp_days else 0, attrs, _RULE, day, 1.0,
        ))
    _insert(
        "ads.regime_verdict",
        ["trade_date", "regime", "confidence", "margin_to_next", "stability_days",
         "changepoint_confirmed", "attributions", "model_version", "data_asof", "compute_latency_ms"],
        rows, step, "规则基线",
    )
    step.note = f"用 {symbol} 的 20 日涨跌写 {_RULE}，共 {len(rows)} 行。阈值：涨过 3% 为牛，跌过 3% 为熊。"
    step.progress = 100


def step_pelt(step: Step) -> None:
    have = _scalar(
        "SELECT count() FROM ads.changepoint_segment WHERE model_version = %(v)s AND series = 'mkt_ret_1d'",
        {"v": _PELT},
    )
    if have:
        step.state = "skipped"
        step.progress = 100
        step.note = f"{_PELT} 已有 {have} 段，未重算。"
        return
    symbol, series = _benchmark()
    if series is None:
        raise RuntimeError("库里没有足够长的收盘序列，变点未写")
    dates, rets, _vols = _ret_vol(series)
    segments = _pelt(rets, penalty=None)
    if len(segments) > 24:
        segments = _pelt(rets, penalty=_penalty(rets) * 4)
    rows = []
    for idx, (lo, hi) in enumerate(segments, start=1):
        chunk = rets[lo:hi]
        start = dates[lo]
        end = dates[hi - 1]
        rows.append((
            start, _PELT, "mkt_ret_1d", idx, start, end, hi - lo,
            sum(chunk) / len(chunk), _std(chunk) * math.sqrt(252),
            0 if idx == 1 else 1, _penalty(rets),
        ))
    _insert(
        "ads.changepoint_segment",
        ["trade_date", "model_version", "series", "segment_id", "start_date", "end_date",
         "n_days", "seg_mean", "seg_ann_vol", "is_changepoint_start", "penalty"],
        rows, step, "变点",
    )
    step.note = f"对 {symbol} 的日收益做 PELT 均值分段，得到 {len(rows)} 段，版本 {_PELT}。"
    step.progress = 100


def step_factors(step: Step) -> None:
    have = _scalar(
        "SELECT count() FROM dws.stock_factor_score WHERE model_version = %(v)s",
        {"v": _FACTOR},
    )
    if have:
        step.state = "skipped"
        step.progress = 100
        step.note = f"{_FACTOR} 已有 {have} 行，未重算。"
        return
    symbols = _liquid_symbols(60)
    if len(symbols) < 20:
        raise RuntimeError("可打分的个股不足 20 只")
    step.note = f"读取 {len(symbols)} 只已入库个股的收盘"
    step.progress = 20
    lit = ",".join(_q(s) for s in symbols)
    raw = CH.query(
        "SELECT symbol, toString(trade_date), close FROM dwd.bar_daily "
        f"WHERE symbol IN ({lit}) AND trade_date >= '2025-10-01' AND close > 0 "
        "ORDER BY symbol, trade_date"
    ).result_rows
    by_symbol: dict[str, list[tuple[str, float]]] = {}
    for symbol, day, close in raw:
        by_symbol.setdefault(str(symbol), []).append((str(day), float(close)))
    dates = sorted({day for rows in by_symbol.values() for day, _c in rows})
    use_dates = dates[-40:]
    rows = []
    for day in use_dates:
        obs = []
        for symbol, series in by_symbol.items():
            idx = {d: i for i, (d, _c) in enumerate(series)}
            if day not in idx:
                continue
            i = idx[day]
            closes = [v for _d, v in series]
            if i < 60:
                continue
            mom20 = closes[i] / closes[i - 20] - 1.0
            mom60 = closes[i] / closes[i - 60] - 1.0
            rev5 = -(closes[i] / closes[i - 5] - 1.0)
            vol = _std([closes[j] / closes[j - 1] - 1.0 for j in range(i - 19, i + 1)])
            obs.append((symbol, mom20, mom60, rev5, vol))
        if len(obs) < 15:
            continue
        z20 = _z([o[1] for o in obs])
        z60 = _z([o[2] for o in obs])
        zrev = _z([o[3] for o in obs])
        zvol = _z([-o[4] for o in obs])
        for n, item in enumerate(obs):
            parts = [z20[n], z60[n], zrev[n], zvol[n]]
            score = sum(parts) / len(parts)
            rows.append((
                day, item[0], _FACTOR, "equal_weight", score, 4,
                z20[n], z60[n], zvol[n], zrev[n], f"{day} 15:00:00",
            ))
    _insert(
        "dws.stock_factor_score",
        ["trade_date", "symbol", "model_version", "method", "score", "n_valid_factors",
         "z_mom_20d", "z_mom_60d", "z_low_vol", "z_reversal_5d", "available_at"],
        rows, step, "横截面打分",
    )
    step.note = f"用成交额靠前的 {len(symbols)} 只个股，在最近 {len(use_dates)} 个交易日写等权 z 分数，共 {len(rows)} 行。"
    step.progress = 100


def _benchmark():
    for symbol in _BENCH:
        series = _closes(symbol)
        if len(series) >= 80:
            return symbol, series
    return "", None


def _ret_vol(series: list[tuple[str, float]]):
    dates, rets, vols = [], [], []
    closes = [v for _d, v in series]
    raw_dates = [d for d, _v in series]
    daily = [0.0]
    for i in range(1, len(closes)):
        daily.append(closes[i] / closes[i - 1] - 1.0)
    for i in range(20, len(closes)):
        dates.append(raw_dates[i])
        rets.append(daily[i])
        vols.append(_std(daily[i - 19:i + 1]) * math.sqrt(252))
    return dates, rets, vols


def _fit_hmm(rets: list[float], vols: list[float]):
    raw = np.column_stack([np.asarray(rets, dtype=float), np.asarray(vols, dtype=float)])
    mu = raw.mean(axis=0)
    sd = raw.std(axis=0)
    sd[sd < 1e-8] = 1.0
    z = (raw - mu) / sd
    try:
        gamma, _means = _em(z, k=3, iters=25)
        if not np.isfinite(gamma).all():
            raise ValueError("non-finite")
    except Exception:  # noqa: BLE001
        gamma = _tercile_gamma(rets)
    order = np.argsort([(gamma[:, j] * raw[:, 0]).sum() / max(gamma[:, j].sum(), 1e-8) for j in range(3)])
    # order[0] 收益最低，order[-1] 收益最高
    vol_of = []
    for j in range(3):
        weight = gamma[:, j].sum()
        vol_of.append(float((gamma[:, j] * raw[:, 1]).sum() / max(weight, 1e-8)))
    mid_vol = float(np.median(vol_of))
    labels = ["震荡", "震荡", "震荡"]
    labels[int(order[0])] = "熊市-高波动" if vol_of[int(order[0])] >= mid_vol else "熊市-低波动"
    labels[int(order[-1])] = "牛市-高波动" if vol_of[int(order[-1])] >= mid_vol else "牛市-低波动"
    state = gamma.argmax(axis=1)
    posterior = gamma.max(axis=1)
    return state, labels, posterior


def _tercile_gamma(rets: list[float]) -> np.ndarray:
    arr = np.asarray(rets, dtype=float)
    lo, hi = np.quantile(arr, [1 / 3, 2 / 3])
    gamma = np.zeros((len(arr), 3))
    gamma[arr <= lo, 0] = 1.0
    gamma[(arr > lo) & (arr < hi), 1] = 1.0
    gamma[arr >= hi, 2] = 1.0
    empty = gamma.sum(axis=1) == 0
    gamma[empty, 1] = 1.0
    return gamma


def _em(z: np.ndarray, k: int, iters: int):
    n, d = z.shape
    means = _init_means(z, k)
    cov = np.ones((k, d))
    trans = np.full((k, k), 0.03 / (k - 1))
    np.fill_diagonal(trans, 0.97)
    pi = np.full(k, 1.0 / k)
    gamma = np.full((n, k), 1.0 / k)
    for _ in range(iters):
        log_b = _log_emit(z, means, cov)
        gamma, xi = _forward_backward(log_b, trans, pi)
        nk = gamma.sum(axis=0) + 1e-6
        means = (gamma.T @ z) / nk[:, None]
        for j in range(k):
            diff = z - means[j]
            cov[j] = (gamma[:, j][:, None] * diff * diff).sum(axis=0) / nk[j]
        cov = np.maximum(cov, 1e-3)
        pi = gamma[0] / max(gamma[0].sum(), 1e-8)
        trans = xi.sum(axis=0)
        trans = trans / np.maximum(trans.sum(axis=1, keepdims=True), 1e-8)
    return gamma, means


def _init_means(z: np.ndarray, k: int) -> np.ndarray:
    order = np.argsort(z[:, 0])
    n = len(z)
    means = []
    for i in range(k):
        lo = int(i * n / k)
        hi = max(lo + 1, int((i + 1) * n / k))
        means.append(z[order[lo:hi]].mean(axis=0))
    return np.vstack(means)


def _log_emit(z: np.ndarray, means: np.ndarray, cov: np.ndarray) -> np.ndarray:
    n, _d = z.shape
    k = means.shape[0]
    out = np.zeros((n, k))
    for j in range(k):
        var = np.maximum(cov[j], 1e-6)
        diff = z - means[j]
        out[:, j] = -0.5 * np.sum(np.log(2 * math.pi * var) + diff * diff / var, axis=1)
    return out


def _forward_backward(log_b: np.ndarray, trans: np.ndarray, pi: np.ndarray):
    n, k = log_b.shape
    log_a = np.log(np.maximum(trans, 1e-12))
    log_pi = np.log(np.maximum(pi, 1e-12))
    alpha = np.empty((n, k))
    alpha[0] = log_pi + log_b[0]
    for t in range(1, n):
        alpha[t] = log_b[t] + _logsumexp(alpha[t - 1][:, None] + log_a, axis=0)
    beta = np.zeros((n, k))
    for t in range(n - 2, -1, -1):
        beta[t] = _logsumexp(log_a + log_b[t + 1][None, :] + beta[t + 1][None, :], axis=1)
    gamma = np.exp(alpha + beta - _logsumexp(alpha + beta, axis=1)[:, None])
    xi = np.zeros((n - 1, k, k))
    for t in range(n - 1):
        score = alpha[t][:, None] + log_a + log_b[t + 1][None, :] + beta[t + 1][None, :]
        score = score - _logsumexp(score.ravel(), axis=0)
        xi[t] = np.exp(score)
    return gamma, xi


def _logsumexp(arr: np.ndarray, axis: int) -> np.ndarray:
    peak = np.max(arr, axis=axis)
    return peak + np.log(np.sum(np.exp(arr - np.expand_dims(peak, axis)), axis=axis))


def _penalty(values: list[float]) -> float:
    var = _std(values) ** 2
    return max(3 * math.log(max(len(values), 2)) * var, 1e-8)


def _pelt(values: list[float], penalty: float | None):
    pen = _penalty(values) if penalty is None else penalty
    n = len(values)
    ps = [0.0]
    ps2 = [0.0]
    for v in values:
        ps.append(ps[-1] + v)
        ps2.append(ps2[-1] + v * v)

    def cost(lo: int, hi: int) -> float:
        m = hi - lo
        if m <= 0:
            return 0.0
        sm = ps[hi] - ps[lo]
        sm2 = ps2[hi] - ps2[lo]
        return sm2 - (sm * sm) / m

    best_at = [0.0] * (n + 1)
    prev = [0] * (n + 1)
    best_at[0] = -pen
    min_len = 15
    for end in range(1, n + 1):
        best = None
        best_lo = 0
        for lo in range(0, end):
            if end - lo < min_len and not (lo == 0 and end == n):
                if not (lo == 0 and end < min_len):
                    continue
            val = best_at[lo] + cost(lo, end) + pen
            if best is None or val < best:
                best = val
                best_lo = lo
        if best is None:
            best = best_at[0] + cost(0, end) + pen
            best_lo = 0
        best_at[end] = best
        prev[end] = best_lo
    spans = []
    cursor = n
    while cursor > 0:
        lo = prev[cursor]
        spans.append((lo, cursor))
        if lo == cursor:
            break
        cursor = lo
    spans.reverse()
    return spans or [(0, n)]


def _changepoint_days() -> set[str]:
    rows = CH.query(
        "SELECT toString(start_date) FROM ads.changepoint_segment "
        "WHERE model_version = %(v)s AND series = 'mkt_ret_1d' AND is_changepoint_start = 1",
        parameters={"v": _PELT},
    ).result_rows
    return {str(r[0]) for r in rows}


def _liquid_symbols(limit: int) -> list[str]:
    rows = CH.query(
        "SELECT symbol FROM ("
        "  SELECT symbol, argMax(amount, available_at) AS amt"
        "  FROM dwd.bar_daily"
        "  WHERE asset_type = 'EQUITY' AND trade_date = ("
        "    SELECT max(trade_date) FROM dwd.bar_daily WHERE asset_type = 'EQUITY'"
        "  )"
        "  GROUP BY symbol"
        "  ORDER BY amt DESC"
        "  LIMIT %(n)s"
        ")",
        parameters={"n": limit},
    ).result_rows
    return [str(r[0]) for r in rows]


def _z(values: list[float]) -> list[float]:
    mu = sum(values) / len(values)
    sd = _std(values)
    if sd < 1e-12:
        return [0.0 for _ in values]
    return [(v - mu) / sd for v in values]


_PLAN = [
    (
        "features",
        "计算日频特征",
        "对热力图和看板会读到的指数、个股和跨资产，用已入库收盘计算波动和动量。某个标的的特征只要已经有行，就跳过。",
        step_features,
    ),
    (
        "pelt",
        "收益变点",
        "对库内指数日收益做 PELT 均值分段，写入股票页读取的 pelt-l2-v1。该版本已有分段则不重算。",
        step_pelt,
    ),
    (
        "rule",
        "规则基线",
        "用同一条收盘的 20 日涨跌写规则状态。涨过 3% 记牛，跌过 3% 记熊，其余记震荡。已有 regime-rule-v1 则跳过。",
        step_rule,
    ),
    (
        "hmm",
        "对角高斯隐状态",
        "用指数日收益和 20 日波动拟合三状态模型，写入看板读取的 hmm-gauss-diag-v2。该版本已有结果则保留，不重拟合。",
        step_hmm,
    ),
    (
        "factors",
        "横截面打分",
        "用已入库、成交额靠前的个股，计算动量、低波动和短期反转的等权 z 分数。已有 xs-factor-v1 则跳过。",
        step_factors,
    ),
]
