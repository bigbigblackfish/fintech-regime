#!/usr/bin/env python3
"""行情更新后把 PELT 变点分段补到指数收益截止日。

由流水线在股票行情入库之后调用（与股票状态同一入口）。
penalty 冻结为库内已发布行的 0.0026295248326980688（l2 成本尺度），不随样本量重估。

增量口径：已确认分段是冻结历史，不重写；检测只对开放尾段运行——
从库内最后一段的起点到最新交易日。尾段内若在已发布区间发现新变点则报错退出；
新变点晚于已发布截止时，收口旧段（同键替换延长）并追加新段。
已发布的 2024-09/2024-10 边界在冻结 penalty 下是全局优化的贴边界解，
全局重算会推翻历史，因此不做全序列重算。

序列口径与试算一致：沪深300 对数收益；空库首次运行按滚动 20 日窗口期起算，
起点 2023-11-06；已有分段时锚定库内首段起点。
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "model_lib"))

import changepoint as CP  # noqa: E402

ROOT = HERE.parents[2]
VERSION = "pelt-l2-v1"
SERIES = "mkt_ret_1d"
BENCH = "000300.SH"
PENALTY = 0.0026295248326980688
COST_MODEL = "l2"
MIN_SIZE = 10
JUMP = 5
# 原试算面板收盘从 2023-10-09 起，滚动 20 日窗口期后序列起点为 2023-11-06。
WINDOW_START = "2023-10-09"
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


def load_signal(anchor: str = "") -> pd.Series:
    text = ch(
        "SELECT toString(trade_date) AS trade_date, close FROM dwd.bar_daily "
        f"WHERE symbol IN ('{BENCH}') AND trade_date >= '{WINDOW_START}' "
        f"ORDER BY trade_date {QSET} FORMAT TSV"
    )
    rows = [line.split("\t") for line in text.splitlines() if line.strip()]
    if len(rows) < 200:
        raise RuntimeError(f"{BENCH} 在 {WINDOW_START} 之后只有 {len(rows)} 行，序列不足以复算分段")
    frame = pd.DataFrame(rows, columns=["trade_date", "close"])
    frame["trade_date"] = pd.to_datetime(frame["trade_date"])
    frame["close"] = pd.to_numeric(frame["close"])
    frame = frame.dropna().sort_values("trade_date").set_index("trade_date")
    closes = frame["close"].astype(float)
    logret = np.log(closes / closes.shift(1)).dropna()
    if anchor:
        # 分段序列起点固定，锚定库内起算日复算，边界才不整体漂移。
        return logret[logret.index >= pd.Timestamp(anchor)]
    warmup = logret.rolling(20).std(ddof=1)
    return logret[warmup.notna()]


def stored_segments() -> pd.DataFrame:
    return ch_df(
        "SELECT toString(trade_date) AS trade_date, segment_id, toString(start_date) AS start_date, "
        "toString(end_date) AS end_date, n_days, seg_mean, seg_ann_vol, is_changepoint_start "
        f"FROM ads.changepoint_segment FINAL "
        f"WHERE model_version = '{VERSION}' AND series = '{SERIES}' "
        f"ORDER BY trade_date {QSET}"
    )


def detect_segments(signal: pd.Series) -> pd.DataFrame:
    res = CP.detect(
        signal.to_numpy(dtype=float), model=COST_MODEL, pen=PENALTY,
        min_size=MIN_SIZE, jump=JUMP,
    )
    if not res.segments:
        raise RuntimeError("PELT 没有产出分段")
    report = CP.segment_report(res, pd.DatetimeIndex(signal.index))
    report["penalty"] = res.penalty
    return report


def main() -> int:
    stored = stored_segments()
    if stored.empty:
        signal = load_signal("")
        report = detect_segments(signal)
        tail_cut = ""
        fresh = report
        base_id = 0
        print(
            f"库内无 {VERSION}/{SERIES} 分段，按全序列起算："
            f"{signal.index.min().date()} ~ {signal.index.max().date()} {len(signal)} 日，{len(report)} 段"
        )
    else:
        anchor = str(stored["start_date"].min())[:10]
        signal = load_signal(anchor)
        tail_start = str(stored["start_date"].max())[:10]
        tail_cut = str(stored["end_date"].max())[:10]
        tail = signal[signal.index >= pd.Timestamp(tail_start)]
        report = detect_segments(tail)
        inside = [
            str(row["start_date"]) for _, row in report.iterrows()
            if bool(row["is_changepoint_start"])
            and tail_start < str(row["start_date"]) <= tail_cut
        ]
        if inside:
            raise RuntimeError(
                f"尾段检测在已发布分段（{tail_start}~{tail_cut}）内部发现新变点 "
                f"{inside[0]}，与冻结历史矛盾，未写入"
            )
        # 尾段第一行是收口段（同键替换库内最后一段），其后为追加段。
        fresh = report[report["end_date"].astype(str) > tail_cut]
        base_id = int(stored["segment_id"].max())
        if not fresh.empty:
            fresh = fresh.copy()
            fresh["segment_id"] = range(base_id, base_id + len(fresh))
        print(
            f"序列 {signal.index.min().date()} ~ {signal.index.max().date()} {len(signal)} 日；"
            f"库内 {len(stored)} 行，尾段 {tail_start}~{tail_cut} 开放重检测得 {len(report)} 段"
        )
    if fresh.empty:
        print(f"变点分段已覆盖到 {signal.index.max().date()}，无新段")
        return 0
    now = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d %H:%M:%S")
    # 尾段收口行沿用库内最后一段的变点起点标记，不因重检测丢失历史标记。
    first_cp = int(stored.iloc[-1]["is_changepoint_start"]) if not stored.empty else None
    rows = []
    for offset, (_, row) in enumerate(fresh.iterrows()):
        is_cp = int(bool(row["is_changepoint_start"]))
        if offset == 0 and first_cp is not None:
            is_cp = first_cp
        rows.append([
            str(row["start_date"]), VERSION, SERIES, int(row["segment_id"]),
            str(row["start_date"]), str(row["end_date"]), int(row["n_days"]),
            float(row["mean"]), float(row["ann_vol"]),
            is_cp, float(PENALTY), now,
        ])
    ch_insert(
        "ads.changepoint_segment",
        ["trade_date", "model_version", "series", "segment_id", "start_date",
         "end_date", "n_days", "seg_mean", "seg_ann_vol", "is_changepoint_start",
         "penalty", "computed_at"],
        rows,
    )
    tail = fresh.iloc[-1]
    print(
        f"写入分段 {len(rows)} 段，最新段 {tail['start_date']} ~ {tail['end_date']}"
        f"（{int(tail['n_days'])} 日），覆盖到 {signal.index.max().date()}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
