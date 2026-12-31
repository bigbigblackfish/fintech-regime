#!/usr/bin/env python3
"""跨资产增量入库后，用冻结参数解码联合 HMM 的新共同日。

由流水线在 MCP_CROSSASSET / MCP_CROSSASSET_BACKFILL 之后调用。
参数首次运行时按库内已发布行的窗口（首日至末日）复算拟合：
fit_diag 是确定性的，同一输入必得同一参数；复算出的逐日状态与后验
必须和库内 720 行完全一致才把参数冻结到 raw/model/cross_hmm_v1.json。
之后每次运行只用这份参数解码，只追加晚于库内截止日的共同日，
不重拟合、不改写历史行、不更新目录。四条输入缺一条的日期不写。
追加行 wf_state / wf_posterior 记 -1（无 walk-forward 预测），与股票 HMM 增量口径一致。
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "packages"))

from core.models.joint import (  # noqa: E402
    N_STATES,
    _forward_backward,
    _log_emit,
    _state_label,
    _viterbi,
    align_cross,
    fit_diag,
)

VERSION = "hmm-cross-diag-v1"
SYMBOLS = {
    "equity": "000300.SH",
    "fx": "JY:110253785",
    "y1": "JY:600020005",
    "y5": "JY:600020009",
    "copper": "JY:1030120001",
    "gold": "JY:1330025173",
}
MIN_OVERLAP = 250
N_ITER = 25
PARAMS_PATH = HERE / "raw" / "model" / "cross_hmm_v1.json"
QSET = "SETTINGS max_memory_usage=250000000, max_threads=1"


def _env() -> dict:
    out = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            out[key.strip()] = value.strip().strip('"').strip("'")
    return out


ENV = _env()


def ch(sql: str) -> str:
    import base64
    import os
    import urllib.request
    url = os.environ.get("CH_HTTP", "").strip()
    if not url:
        url = f"http://127.0.0.1:{ENV.get('CH_HTTP_PORT', '8123')}/"
    if not url.endswith("/"):
        url += "/"
    req = urllib.request.Request(url, data=sql.encode("utf-8"), method="POST")
    token = f"{ENV['CH_USER']}:{ENV['CH_PASSWORD']}".encode("utf-8")
    req.add_header("Authorization", "Basic " + base64.b64encode(token).decode("ascii"))
    with urllib.request.urlopen(req, timeout=120) as resp:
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


def load_series() -> dict[str, list[tuple[str, float]]]:
    grouped = {key: [] for key in SYMBOLS}
    for key, code in SYMBOLS.items():
        text = ch(
            "SELECT toString(trade_date), close FROM dwd.bar_daily "
            f"WHERE symbol = '{code}' ORDER BY trade_date {QSET} FORMAT TSV"
        )
        for line in text.splitlines():
            if not line.strip():
                continue
            day, close = (line.split("\t") + ["", ""])[:2]
            if close in ("", "\\N"):
                continue
            grouped[key].append((day[:10], float(close)))
    return grouped


def stored_rows() -> pd.DataFrame:
    return ch_df(
        "SELECT toString(trade_date) AS trade_date, hmm_state, regime_label, posterior "
        f"FROM ads.regime_hmm FINAL WHERE model_version = '{VERSION}' "
        f"ORDER BY trade_date {QSET}"
    )


def _standardize(center: np.ndarray, scale: np.ndarray, raw: np.ndarray) -> np.ndarray:
    return np.clip((raw - center) / scale, -4.0, 4.0)


def _fit_payload(rows: list[tuple]) -> tuple[dict, np.ndarray]:
    raw = np.asarray([row[1:] for row in rows], dtype=float)
    center = raw.mean(axis=0)
    scale = raw.std(axis=0, ddof=0)
    scale = np.where(scale < 1e-8, 1.0, scale)
    fitted = fit_diag(_standardize(center, scale, raw), n_iter=N_ITER, k=N_STATES)
    if fitted is None:
        raise RuntimeError("三状态拟合没有收敛，参数未冻结")
    states = fitted["states"]
    labels: dict[int, str] = {}
    used: set[str] = set()
    for state in range(N_STATES):
        mask = states == state
        means = raw[mask].mean(axis=0) if mask.any() else np.zeros(4)
        labels[state] = _state_label(means, used)
    payload = {
        "model_version": VERSION,
        "fit_start": rows[0][0],
        "fit_end": rows[-1][0],
        "n_overlap": len(rows),
        "center": [round(float(v), 10) for v in center],
        "scale": [round(float(v), 10) for v in scale],
        "clip_sigma": 4.0,
        "means": np.round(fitted["means"], 10).tolist(),
        "var": np.round(fitted["var"], 10).tolist(),
        "trans": np.round(fitted["trans"], 10).tolist(),
        "start": np.round(fitted["start"], 10).tolist(),
        "state_labels": {str(state): labels[state] for state in range(N_STATES)},
    }
    # fit_diag 返回的 gamma 是最后一次 E 步（参数末次更新前）的后验，
    # 库内已发布行的 posterior 就是这份；核对必须用它，不能用冻结参数重算的。
    return payload, fitted["gamma"]


def _decode(payload: dict, rows: list[tuple]) -> tuple[list[int], np.ndarray]:
    raw = np.asarray([row[1:] for row in rows], dtype=float)
    observed = _standardize(
        np.asarray(payload["center"], dtype=float),
        np.asarray(payload["scale"], dtype=float),
        raw,
    )
    log_b = _log_emit(
        observed,
        np.asarray(payload["means"], dtype=float),
        np.asarray(payload["var"], dtype=float),
    )
    trans = np.asarray(payload["trans"], dtype=float)
    start = np.asarray(payload["start"], dtype=float)
    states = _viterbi(log_b, trans, start)
    gamma = _forward_backward(log_b, trans, start)[0]
    return [int(s) for s in states], gamma


def _bootstrap_params(rows: list[tuple], stored: pd.DataFrame) -> dict:
    """按库内已发布窗口复算拟合，逐日核对一致后冻结参数。"""
    if stored.empty:
        if len(rows) < MIN_OVERLAP:
            raise RuntimeError(f"共同日只有 {len(rows)} 个，不足 {MIN_OVERLAP}，参数未冻结")
        window = rows
    else:
        first = str(stored["trade_date"].min())[:10]
        last = str(stored["trade_date"].max())[:10]
        window = [row for row in rows if first <= row[0] <= last]
        if len(window) != len(stored):
            raise RuntimeError(
                f"库内窗口 {first}~{last} 应有 {len(stored)} 个共同日，"
                f"序列对齐后只有 {len(window)} 个，历史输入已变，参数未冻结"
            )
    payload, gamma_win = _fit_payload(window)
    states, _ = _decode(payload, window)
    if not stored.empty:
        mismatch = 0
        worst = 0.0
        position = {r[0]: i for i, r in enumerate(window)}
        for _, row in stored.iterrows():
            day = str(row["trade_date"])[:10]
            pos = position[day]
            if states[pos] != int(row["hmm_state"]):
                mismatch += 1
                continue
            worst = max(worst, abs(float(gamma_win[pos, states[pos]]) - float(row["posterior"])))
        if mismatch or worst > 1e-6:
            raise RuntimeError(
                f"复算与库内已发布行不一致：状态错 {mismatch} 日，最大后验差 {worst:.3g}，参数未冻结"
            )
        print(f"复算拟合与库内 {len(stored)} 行逐日一致（最大后验差 {worst:.3g}）")
    PARAMS_PATH.parent.mkdir(parents=True, exist_ok=True)
    PARAMS_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已冻结 {VERSION} 参数，写入 {PARAMS_PATH.name}（拟合窗 {payload['fit_start']}~{payload['fit_end']}）")
    return payload


def _decode_tail(payload: dict, tail_rows: list[tuple], prev_state: int) -> tuple[list[int], np.ndarray]:
    """历史末日状态固定为条件，只对新块前向解码。

    延长序列的全局 Viterbi 会重排历史前缀（2026-12-17 实测 720 行里有 9 日会翻），
    与「不改写历史」矛盾。条件解码把库内末日状态当确定值，新块内做
    维特比选路、前向后向算后验：历史零改写，新日状态只依赖冻结路径和新观测。
    """
    raw = np.asarray([row[1:] for row in tail_rows], dtype=float)
    observed = _standardize(
        np.asarray(payload["center"], dtype=float),
        np.asarray(payload["scale"], dtype=float),
        raw,
    )
    log_b = _log_emit(
        observed,
        np.asarray(payload["means"], dtype=float),
        np.asarray(payload["var"], dtype=float),
    )
    trans = np.asarray(payload["trans"], dtype=float)
    log_trans = np.log(np.clip(trans, 1e-12, None))
    count, k = log_b.shape
    delta = np.empty((count, k))
    psi = np.zeros((count, k), dtype=int)
    delta[0] = log_trans[prev_state] + log_b[0]
    for step in range(1, count):
        scores = delta[step - 1][:, None] + log_trans
        psi[step] = np.argmax(scores, axis=0)
        delta[step] = scores[psi[step], np.arange(k)] + log_b[step]
    path = np.empty(count, dtype=int)
    path[-1] = int(np.argmax(delta[-1]))
    for step in range(count - 2, -1, -1):
        path[step] = psi[step + 1, path[step + 1]]
    emit = np.exp(log_b)
    alpha = np.empty((count, k))
    alpha[0] = trans[prev_state] * emit[0]
    for step in range(1, count):
        alpha[step] = emit[step] * (alpha[step - 1] @ trans)
    beta = np.zeros((count, k))
    beta[-1] = 1.0
    for step in range(count - 2, -1, -1):
        beta[step] = trans @ (emit[step + 1] * beta[step + 1])
    gamma = alpha * beta
    gamma = gamma / np.maximum(gamma.sum(axis=1, keepdims=True), 1e-300)
    return [int(s) for s in path], gamma


def main() -> int:
    series = load_series()
    rows = align_cross(series)
    if len(rows) < MIN_OVERLAP:
        print(f"共同日只有 {len(rows)} 个，不足 {MIN_OVERLAP}，本轮不解码")
        return 0
    stored = stored_rows()
    if PARAMS_PATH.is_file():
        payload = json.loads(PARAMS_PATH.read_text(encoding="utf-8"))
        print(f"使用已冻结参数（拟合窗 {payload['fit_start']}~{payload['fit_end']}）")
    else:
        payload = _bootstrap_params(rows, stored)
    if stored.empty:
        fresh_rows = rows
        states, gamma = _decode(payload, rows)
        print(f"库内无 {VERSION} 行，整段解码 {rows[0][0]} ~ {rows[-1][0]} 共 {len(rows)} 日")
    else:
        last_day = str(stored["trade_date"].max())[:10]
        prev_state = int(stored.iloc[-1]["hmm_state"])
        fresh_rows = [row for row in rows if row[0] > last_day]
        if not fresh_rows:
            print(f"联合 HMM 已覆盖到 {last_day}，共同截止未前进，无追加")
            return 0
        states, gamma = _decode_tail(payload, fresh_rows, prev_state)
        print(
            f"共同日 {rows[0][0]} ~ {rows[-1][0]} 共 {len(rows)} 日；"
            f"库内 {len(stored)} 行截止 {last_day}（末日状态 {prev_state}），"
            f"条件解码新共同日 {fresh_rows[0][0]} ~ {fresh_rows[-1][0]} 共 {len(fresh_rows)} 日"
        )
    labels = payload["state_labels"]
    now = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d %H:%M:%S")
    out = []
    for i, row in enumerate(fresh_rows):
        day = row[0]
        out.append([
            day, VERSION, 1, states[i], labels[str(states[i])],
            float(np.round(gamma[i, states[i]], 6)), -1, -1.0,
            float(row[1]), now, f"{day} 16:00:00",
        ])
    ch_insert(
        "ads.regime_hmm",
        ["trade_date", "model_version", "ema_span", "hmm_state", "regime_label",
         "posterior", "wf_state", "wf_posterior", "bench_ret", "computed_at", "available_at"],
        out,
    )
    tail = out[-1]
    print(f"写入联合 HMM 新共同日 {len(out)} 行，最新 {tail[0]} {tail[4]} 后验 {tail[5]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
