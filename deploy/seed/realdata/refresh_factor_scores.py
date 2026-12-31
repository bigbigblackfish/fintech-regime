#!/usr/bin/env python3
"""日频特征更新后，把横截面等权打分补到特征截止日。

只追加 xs-factor-v1 / equal_weight 里还没有的交易日。每一天只用当天股票横截面，
不重估 IC，不改已有打分。指数不进入这个横截面。
"""
from __future__ import annotations

import base64
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo
from io import StringIO
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "model_lib"))

import xs_score as XS  # noqa: E402

ROOT = HERE.parents[2]
VERSION = "xs-factor-v1"
METHOD = "equal_weight"
QSET = "SETTINGS max_memory_usage=250000000, max_threads=1"
SOURCE_COLS = [spec[0] for spec in XS.FACTORS.values()]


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
    url = os.environ.get("CH_HTTP", "").strip()
    if not url:
        return f"http://127.0.0.1:{ENV.get('CH_HTTP_PORT', '8123')}/"
    return url if url.endswith("/") else url + "/"


def ch(sql: str) -> str:
    req = urllib.request.Request(_ch_url(), data=sql.encode("utf-8"), method="POST")
    token = f"{ENV['CH_USER']}:{ENV['CH_PASSWORD']}".encode("utf-8")
    req.add_header("Authorization", "Basic " + base64.b64encode(token).decode("ascii"))
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            body = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise RuntimeError(detail[:800]) from exc
    if body.startswith("Code:") or "Exception" in body[:200]:
        raise RuntimeError(body[:800])
    return body


def ch_df(sql: str) -> pd.DataFrame:
    text = ch(sql + " FORMAT TSVWithNames")
    if not text.strip():
        return pd.DataFrame()
    return pd.read_csv(StringIO(text), sep="\t", na_values=["\\N"])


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


def _day(sql: str) -> str:
    text = ch(sql).strip()
    if not text or text == "\\N" or text.startswith("1970-"):
        return ""
    return text[:10]


def main() -> int:
    scored = _day(
        "SELECT toString(max(trade_date)) FROM dws.stock_factor_score "
        f"WHERE model_version = '{VERSION}' AND method = '{METHOD}' {QSET}"
    )
    features = _day(
        "SELECT toString(max(trade_date)) FROM dws.daily_features "
        f"WHERE feature_version = 'real-feat-v1' {QSET}"
    )
    if not scored:
        print("还没有 xs-factor-v1 等权打分，这条补算不回填全历史。")
        return 1
    if not features or features <= scored:
        print(f"横截面打分已到 {scored}，特征截止 {features or '无'}，新增 0 行。")
        return 0
    cols = ", ".join(SOURCE_COLS)
    frame = ch_df(
        "SELECT toString(trade_date) AS day, symbol, "
        + ", ".join(f"argMax({name}, computed_at) AS {name}" for name in SOURCE_COLS)
        + " FROM dws.daily_features "
        "WHERE feature_version = 'real-feat-v1' "
        f"AND trade_date > toDate('{scored}') AND trade_date <= toDate('{features}') "
        "AND symbol IN (SELECT symbol FROM dws.bar_symbol_span WHERE asset_type = 'EQUITY') "
        "GROUP BY trade_date, symbol "
        "ORDER BY trade_date, symbol "
        + QSET
    )
    if frame.empty:
        print(f"特征晚于 {scored} 的股票行为空，新增 0 行。")
        return 0
    frame = frame.rename(columns={"day": "trade_date"})
    panel = XS.build_factor_panel(frame)
    scored_frame = XS.composite(panel, method="equal")
    scored_frame = scored_frame[(scored_frame["n_valid_factors"] > 0) & scored_frame["score"].notna()].copy()
    now = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d %H:%M:%S")
    zcols = [f"z_{name}" for name in XS.FACTORS]
    rows = []
    for record in scored_frame.itertuples(index=False):
        day = str(record.trade_date)[:10]
        row = [
            day,
            record.symbol,
            VERSION,
            METHOD,
            round(float(record.score), 5),
            int(record.n_valid_factors),
        ]
        for name in XS.FACTORS:
            value = getattr(record, f"z_{name}")
            row.append(None if pd.isna(value) else round(float(value), 5))
        row.append(now)
        row.append(f"{day} 15:00:00")
        rows.append(row)
    insert_cols = [
        "trade_date", "symbol", "model_version", "method", "score", "n_valid_factors",
        *zcols, "computed_at", "available_at",
    ]
    for start in range(0, len(rows), 2000):
        ch_insert("dws.stock_factor_score", insert_cols, rows[start:start + 2000])
    latest = _day(
        "SELECT toString(max(trade_date)) FROM dws.stock_factor_score "
        f"WHERE model_version = '{VERSION}' AND method = '{METHOD}' {QSET}"
    )
    print(f"横截面打分追加 {len(rows)} 行，截止 {latest}，特征截止 {features}。已有 {scored} 及以前的行未改。")
    return 0 if latest == features else 1


if __name__ == "__main__":
    raise SystemExit(main())
