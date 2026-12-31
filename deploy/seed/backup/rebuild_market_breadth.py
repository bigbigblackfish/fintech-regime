#!/usr/bin/env python3
"""自 ods.market_bar 重算 ods.market_breadth（每日涨跌家数等，docs/19）。

全市场 A 股入库后应重跑本脚本，使 n_advancers / n_decliners 具备全市场口径。

用法：
  python deploy/seed/backup/rebuild_market_breadth.py
  python deploy/seed/backup/rebuild_market_breadth.py --since 2025-01-01
"""
from __future__ import annotations

import argparse
import io
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
REALDATA = ROOT / "deploy" / "seed" / "realdata"
sys.path.insert(0, str(REALDATA))
sys.path.insert(0, str(ROOT / "packages"))

from etl_transform import CLOSE_TS, build_breadth  # noqa: E402
from update_orchestrator import ch  # noqa: E402

BREADTH_COLS = [
    "trade_date", "n_equities", "n_advancers", "n_decliners", "n_unchanged",
    "n_limit_up", "n_limit_down", "pct_above_ma20", "pct_above_ma60",
    "median_ret_1d", "mean_ret_1d", "cross_sec_vol", "amount_total", "available_at",
]


def load_equity_bars(since: str | None) -> pd.DataFrame:
    """读 dwd.bar_daily（已去重），禁止 ods.market_bar FINAL 全表拉回。"""
    where = "asset_type = 'EQUITY'"
    if since:
        where += f" AND trade_date >= '{since}'"
    sql = (
        "SELECT symbol, toString(trade_date) AS date, close, amount, "
        "'EQUITY' AS asset_type "
        f"FROM dwd.bar_daily WHERE {where} "
        "ORDER BY symbol, trade_date "
        "SETTINGS max_memory_usage = 250000000, max_threads = 1 "
        "FORMAT TSVWithNames"
    )
    raw = ch(sql)
    if not raw.strip():
        return pd.DataFrame()
    df = pd.read_csv(io.StringIO(raw), sep="\t")
    df["date"] = pd.to_datetime(df["date"])
    return df


def insert_breadth(b: pd.DataFrame) -> int:
    if b.empty:
        return 0
    bb = b.copy()
    bb["trade_date"] = bb["trade_date"].dt.strftime("%Y-%m-%d")
    bb["available_at"] = bb["trade_date"] + " " + CLOSE_TS
    body = "\n".join(
        "\t".join(str(row[c]) for c in BREADTH_COLS) for _, row in bb.iterrows()
    )
    ch(
        f"INSERT INTO ods.market_breadth ({','.join(BREADTH_COLS)}) "
        f"FORMAT TabSeparated\n{body}"
    )
    return len(bb)


def main() -> int:
    ap = argparse.ArgumentParser(description="重算市场宽度（涨跌家数）")
    ap.add_argument("--since", help="仅重算该日及之后（YYYY-MM-DD）")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    bars = load_equity_bars(args.since)
    print(f"[info] EQUITY 行情行 {len(bars)}，标的 {bars['symbol'].nunique() if len(bars) else 0}")
    if bars.empty:
        print("[fail] 无行情可算")
        return 1

    breadth = build_breadth(bars)
    print(f"[info] 宽度交易日 {len(breadth)}")
    if args.dry_run:
        print(breadth.tail(5).to_string(index=False))
        return 0

    n = insert_breadth(breadth)
    print(f"[ok] 已写入 ods.market_breadth {n} 行（ReplacingMergeTree，按 computed_at 去重）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
