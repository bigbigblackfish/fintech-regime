#!/usr/bin/env python3
"""行情更新后把股票状态补到当前截止日。

由流水线在股票行情入库之后调用。只追加尚未写入的交易日，不改已有行。
hmm-gauss-diag-v2 第一次运行时按已发布的 3 状态拟合，并把参数写到
raw/model/hmm_live_v2.json。之后每次只用这份参数解码新交易日。
规则基线按沪深300近20日涨跌补到同一截止日。
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "model_lib"))

from feature_build import Standardizer  # noqa: E402

ROOT = HERE.parents[2]
HMM_VERSION = "hmm-gauss-diag-v2"
RULE_VERSION = "regime-rule-v1"
TRAIN_END = "2025-06-30"
EMA_SPAN = 3
HMM_FEATURES = [
    "mkt_ret_1d", "vol_20d", "mom_60d", "breadth_ma20",
    "limit_up_xsec", "xs_vol", "amt_z20", "smallcap_spread",
]
INDEXES = ("000300.SH", "000852.SH", "000016.SH")
QSET = "SETTINGS max_memory_usage=250000000, max_threads=1"
PARAMS_PATH = HERE / "raw" / "model" / "hmm_live_v2.json"
PUBLISHED_K = 3


def _env() -> dict:
    out = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            out[key.strip()] = value.strip().strip('"').strip("'")
    return out


ENV = _env()


def _ch_url() -> str:
    import os
    url = os.environ.get("CH_HTTP", "").strip()
    if not url:
        return f"http://127.0.0.1:{ENV.get('CH_HTTP_PORT', '8123')}/"
    return url if url.endswith("/") else url + "/"


def ch(sql: str) -> str:
    import urllib.request
    req = urllib.request.Request(
        _ch_url(),
        data=sql.encode("utf-8"),
        method="POST",
    )
    token = f"{ENV['CH_USER']}:{ENV['CH_PASSWORD']}".encode("utf-8")
    import base64
    req.add_header("Authorization", "Basic " + base64.b64encode(token).decode("ascii"))
    with urllib.request.urlopen(req, timeout=60) as resp:
        body = resp.read().decode("utf-8")
    if body.startswith("Code:") or "Exception" in body[:200]:
        raise RuntimeError(body[:800])
    return body


def ch_df(sql: str) -> pd.DataFrame:
    text = ch(sql + " FORMAT TSVWithNames")
    if not text.strip():
        return pd.DataFrame()
    from io import StringIO
    return pd.read_csv(StringIO(text), sep="\t")


def ch_insert(table: str, cols: list[str], rows: list[list]) -> None:
    if not rows:
        return

    def cell(value) -> str:
        if value is None or (isinstance(value, float) and np.isnan(value)):
            return "\\N"
        if isinstance(value, (int, np.integer)):
            return str(int(value))
        if isinstance(value, (float, np.floating)):
            return f"{float(value):.10g}"
        return str(value).replace("\\", "/").replace("\t", " ").replace("\n", " ")

    body = "\n".join("\t".join(cell(item) for item in row) for row in rows) + "\n"
    sql = f"INSERT INTO {table} ({','.join(cols)}) FORMAT TabSeparated\n{body}"
    ch(sql)


def load_features() -> tuple[pd.DataFrame, pd.Series, pd.Series]:
    symbols = ",".join(f"'{code}'" for code in INDEXES)
    panel = ch_df(
        "SELECT toString(trade_date) AS trade_date, symbol, close, amount "
        "FROM dwd.bar_daily "
        f"WHERE symbol IN ({symbols}) "
        "ORDER BY symbol, trade_date "
        + QSET
    )
    breadth = ch_df(
        "SELECT toString(trade_date) AS trade_date, "
        "argMax(n_equities, computed_at) AS n_equities, "
        "argMax(n_limit_up, computed_at) AS n_limit_up, "
        "argMax(pct_above_ma20, computed_at) AS pct_above_ma20, "
        "argMax(cross_sec_vol, computed_at) AS cross_sec_vol "
        "FROM ods.market_breadth GROUP BY trade_date ORDER BY trade_date "
        + QSET
    )
    panel["trade_date"] = pd.to_datetime(panel["trade_date"])
    breadth["trade_date"] = pd.to_datetime(breadth["trade_date"])
    wide = panel.pivot(index="trade_date", columns="symbol", values="close").sort_index()
    amt = panel.pivot(index="trade_date", columns="symbol", values="amount").sort_index()
    br = breadth.set_index("trade_date").sort_index()
    hs300 = wide["000300.SH"]
    logret = np.log(hs300 / hs300.shift(1))
    feats = pd.DataFrame(index=wide.index)
    feats["mkt_ret_1d"] = logret
    feats["vol_20d"] = logret.rolling(20).std(ddof=1) * np.sqrt(252)
    feats["mom_60d"] = np.log(hs300 / hs300.shift(60))
    feats["breadth_ma20"] = br["pct_above_ma20"]
    feats["limit_up_xsec"] = br["n_limit_up"].astype(float) / br["n_equities"].astype(float)
    feats["xs_vol"] = br["cross_sec_vol"]
    amount = np.log(amt["000300.SH"].replace(0, np.nan))
    feats["amt_z20"] = (amount - amount.rolling(20).mean()) / amount.rolling(20).std(ddof=1)
    feats["smallcap_spread"] = (
        np.log(wide["000852.SH"] / wide["000852.SH"].shift(20))
        - np.log(wide["000016.SH"] / wide["000016.SH"].shift(20))
    )
    feats.index.name = "trade_date"
    return feats, logret.rename("bench_ret"), hs300.sort_index()


def extend_rule(closes: pd.Series, have: set[str]) -> int:
    dates = list(closes.index)
    values = list(closes.astype(float))
    rows = []
    prev = ""
    run = 0
    for i in range(20, len(values)):
        window = [values[j] / values[j - 1] - 1.0 for j in range(i - 19, i + 1)]
        r20 = values[i] / values[i - 20] - 1.0
        vol = float(np.std(window, ddof=1) * np.sqrt(252))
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
        day = dates[i].strftime("%Y-%m-%d")
        if day in have:
            continue
        attrs = json.dumps(
            [{"name": "20日收益", "value": round(r20, 4)}, {"name": "20日波动", "value": round(vol, 4)}],
            ensure_ascii=False,
        )
        rows.append([
            day, regime, 0.7 if regime != "RANGE" else 0.55, 0.15, run,
            0, attrs, RULE_VERSION, day, 1.0,
        ])
    ch_insert(
        "ads.regime_verdict",
        ["trade_date", "regime", "confidence", "margin_to_next", "stability_days",
         "changepoint_confirmed", "attributions", "model_version", "data_asof", "compute_latency_ms"],
        rows,
    )
    return len(rows)


def _smooth(feats: pd.DataFrame) -> pd.DataFrame:
    frame = feats[HMM_FEATURES].dropna(how="any")
    return frame.ewm(span=EMA_SPAN, min_periods=1).mean()


def _logsumexp(values: np.ndarray, axis: int) -> np.ndarray:
    peak = np.max(values, axis=axis)
    return peak + np.log(np.sum(np.exp(values - np.expand_dims(peak, axis)), axis=axis))


def _log_emit(observed: np.ndarray, means: np.ndarray, covars: np.ndarray) -> np.ndarray:
    count, _width = observed.shape
    states = means.shape[0]
    log_b = np.empty((count, states))
    for state in range(states):
        var = np.maximum(covars[state], 1e-8)
        diff = observed - means[state]
        log_b[:, state] = -0.5 * np.sum(np.log(2 * np.pi * var) + diff * diff / var, axis=1)
    return log_b


def _decode_diag(observed: np.ndarray, startprob: np.ndarray, transmat: np.ndarray,
                 means: np.ndarray, covars: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """对角高斯 HMM 的维特比路径和最大后验。日常计算不依赖 hmmlearn。"""
    log_b = _log_emit(observed, means, covars)
    log_a = np.log(np.maximum(transmat, 1e-12))
    log_pi = np.log(np.maximum(startprob, 1e-12))
    count, states = log_b.shape
    delta = np.empty((count, states))
    psi = np.zeros((count, states), dtype=int)
    delta[0] = log_pi + log_b[0]
    for step in range(1, count):
        scores = delta[step - 1][:, None] + log_a
        psi[step] = np.argmax(scores, axis=0)
        delta[step] = scores[psi[step], np.arange(states)] + log_b[step]
    path = np.empty(count, dtype=int)
    path[-1] = int(np.argmax(delta[-1]))
    for step in range(count - 2, -1, -1):
        path[step] = psi[step + 1, path[step + 1]]
    alpha = np.empty((count, states))
    alpha[0] = log_pi + log_b[0]
    for step in range(1, count):
        alpha[step] = log_b[step] + _logsumexp(alpha[step - 1][:, None] + log_a, axis=0)
    beta = np.zeros((count, states))
    for step in range(count - 2, -1, -1):
        beta[step] = _logsumexp(log_a + log_b[step + 1][None, :] + beta[step + 1][None, :], axis=1)
    gamma = np.exp(alpha + beta - _logsumexp(alpha + beta, axis=1)[:, None])
    return path, gamma.max(axis=1)


def _fit_payload(smoothed: pd.DataFrame) -> dict:
    train = smoothed[smoothed.index <= pd.Timestamp(TRAIN_END)]
    if len(train) < 252:
        raise RuntimeError(f"训练窗只有 {len(train)} 日，不足 252 日，股票模型未固定")
    import hmm_regime as H
    scaler = Standardizer.fit(train)
    scaled = scaler.transform(smoothed)
    result = H.select_k(
        scaled[HMM_FEATURES].loc[train.index].to_numpy(),
        k_range=range(PUBLISHED_K, PUBLISHED_K + 1),
        n_init=8,
    )
    labels = H.label_states(result.model, scaler, HMM_FEATURES, train)
    observed = scaled[HMM_FEATURES].to_numpy()
    library_path = result.model.decode(observed)[1]
    library_post = result.model.predict_proba(observed).max(axis=1)
    covars = np.asarray(result.model.covars_, dtype=float)
    if covars.ndim == 3:
        covars = np.stack([np.diag(item) for item in covars])
    numpy_path, numpy_post = _decode_diag(
        observed,
        np.asarray(result.model.startprob_, dtype=float),
        np.asarray(result.model.transmat_, dtype=float),
        np.asarray(result.model.means_, dtype=float),
        covars,
    )
    if not np.array_equal(library_path, numpy_path):
        mismatch = int(np.sum(library_path != numpy_path))
        raise RuntimeError(f"对角高斯解码与 hmmlearn 路径不一致 {mismatch}/{len(library_path)} 日，参数未保存")
    post_gap = float(np.max(np.abs(library_post - numpy_post)))
    tail_gap = float(abs(library_post[-1] - numpy_post[-1]))
    if tail_gap > 1e-4:
        raise RuntimeError(f"最新交易日后验差 {tail_gap:.6g}，参数未保存")
    if post_gap > 1e-4:
        print(f"路径一致。后验最大差 {post_gap:.6f}，最新交易日差 {tail_gap:.6f}")
    return {
        "model_version": HMM_VERSION,
        "k": int(result.k),
        "ema_span": EMA_SPAN,
        "train_end": TRAIN_END,
        "features": HMM_FEATURES,
        "startprob": np.round(result.model.startprob_, 8).tolist(),
        "transmat": np.round(result.model.transmat_, 8).tolist(),
        "means": np.round(result.model.means_, 8).tolist(),
        "covars": np.round(covars, 8).tolist(),
        "scaler_mean": {name: round(float(scaler.mean[name]), 8) for name in HMM_FEATURES},
        "scaler_std": {name: round(float(scaler.std[name]), 8) for name in HMM_FEATURES},
        "clip_sigma": scaler.clip_sigma,
        "state_names": {str(state): labels["names"][state] for state in range(result.k)},
    }


def _load_params() -> dict | None:
    if not PARAMS_PATH.is_file():
        return None
    return json.loads(PARAMS_PATH.read_text(encoding="utf-8"))


def _save_params(payload: dict) -> None:
    PARAMS_PATH.parent.mkdir(parents=True, exist_ok=True)
    PARAMS_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def decode_saved(feats: pd.DataFrame, payload: dict) -> pd.DataFrame:
    smoothed = _smooth(feats)
    scaler = Standardizer(
        mean=pd.Series({name: float(payload["scaler_mean"][name]) for name in HMM_FEATURES}),
        std=pd.Series({name: float(payload["scaler_std"][name]) for name in HMM_FEATURES}),
        clip_sigma=float(payload.get("clip_sigma", 4.0)),
    )
    observed = scaler.transform(smoothed)[HMM_FEATURES].to_numpy()
    path, posterior = _decode_diag(
        observed,
        np.asarray(payload["startprob"], dtype=float),
        np.asarray(payload["transmat"], dtype=float),
        np.asarray(payload["means"], dtype=float),
        np.asarray(payload["covars"], dtype=float),
    )
    names = payload["state_names"]
    return pd.DataFrame({
        "hmm_state": path,
        "regime_label": [names[str(int(state))] for state in path],
        "posterior": np.round(posterior, 6),
    }, index=smoothed.index)


def main() -> int:
    feats, bench, closes = load_features()
    usable = feats[HMM_FEATURES].dropna(how="any")
    print(
        f"特征 {usable.index.min().date()} ~ {usable.index.max().date()} "
        f"{len(usable)} 日，行情截止 {feats.index.max().date()}"
    )
    payload = _load_params()
    if payload is None:
        payload = _fit_payload(_smooth(feats))
        _save_params(payload)
        print(f"已固定 {HMM_VERSION} 参数 K={payload['k']}，写入 {PARAMS_PATH.name}")
    else:
        print(f"使用已固定参数 K={payload['k']}")
    decoded = decode_saved(feats, payload)
    print(f"解码 {decoded.index.min().date()} ~ {decoded.index.max().date()} {len(decoded)} 日")
    stored = ch_df(
        "SELECT toString(trade_date) AS trade_date, regime_label "
        f"FROM ads.regime_hmm FINAL WHERE model_version = '{HMM_VERSION}' "
        "ORDER BY trade_date " + QSET
    )
    if stored.empty:
        fresh = decoded
        print(f"库内 {HMM_VERSION} 还没有行")
    else:
        stored["trade_date"] = pd.to_datetime(stored["trade_date"])
        last_day = stored["trade_date"].max()
        print(f"库内 {HMM_VERSION} {len(stored)} 行，截止 {last_day.date()}")
        fresh = decoded[decoded.index > last_day]
    if len(fresh):
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rows = []
        for day, row in fresh.iterrows():
            ret = bench.reindex([day]).iloc[0]
            rows.append([
                day.strftime("%Y-%m-%d"), HMM_VERSION, EMA_SPAN, int(row["hmm_state"]),
                row["regime_label"], float(row["posterior"]), -1, -1.0,
                None if pd.isna(ret) else float(ret), now, f"{day.strftime('%Y-%m-%d')} 15:00:00",
            ])
        ch_insert(
            "ads.regime_hmm",
            ["trade_date", "model_version", "ema_span", "hmm_state", "regime_label",
             "posterior", "wf_state", "wf_posterior", "bench_ret", "computed_at", "available_at"],
            rows,
        )
        print(f"写入 HMM 新交易日 {len(rows)} 行，最新 {rows[-1][0]} {rows[-1][4]} 后验 {rows[-1][5]}")
    else:
        print("HMM 已覆盖到最新特征日")

    rule_days = ch(
        f"SELECT toString(trade_date) FROM ads.regime_verdict FINAL "
        f"WHERE model_version = '{RULE_VERSION}' {QSET} FORMAT TSV"
    )
    have_rule = {line.strip() for line in rule_days.splitlines() if line.strip()}
    added = extend_rule(closes.dropna(), have_rule)
    print(f"写入规则基线新交易日 {added} 行")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
