#!/usr/bin/env python3
"""
模型数据抽取 —— 从 ClickHouse 导出建模所需的真实面板数据。

只导出，不加工、不补值。缺失即缺失。
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "deploy" / "seed" / "realdata" / "raw" / "model"
OUT.mkdir(parents=True, exist_ok=True)


def env() -> dict:
    e = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            e[k.strip()] = v.strip().strip('"').strip("'")
    return e


ENV = env()


def ch(sql: str) -> str:
    r = subprocess.run(
        ["curl", "-s", "-u", f"{ENV['CH_USER']}:{ENV['CH_PASSWORD']}",
         "--data-binary", sql + " FORMAT TSVWithNames", f"http://localhost:{ENV.get('CH_HTTP_PORT', '8123')}/"],
        capture_output=True, text=True,
    )
    out = r.stdout or ""
    if out.startswith("Code:") or "Exception" in out[:200]:
        raise RuntimeError(f"CH error:\n{out[:600]}")
    return out


_QSET = "SETTINGS max_memory_usage = 250000000, max_threads = 1"


def main() -> None:
    # 行情一律读 dwd.bar_daily（已去重）。禁止 ods.market_bar FINAL 全表导出。
    # 1) 指数收盘面板（HMM 的输入源）
    panel = ch(f"""
        SELECT toString(trade_date) AS trade_date, symbol, close
        FROM dwd.bar_daily
        WHERE asset_type = 'INDEX'
        ORDER BY symbol, trade_date
        {_QSET}
    """)
    p = OUT / "index_panel.tsv"
    p.write_text(panel)
    df = pd.read_csv(p, sep="\t", parse_dates=["trade_date"])
    print(f"[index_panel]   {df['symbol'].nunique()} 指数 × {df['trade_date'].nunique()} 交易日 "
          f"= {len(df)} 行  {df.trade_date.min().date()}~{df.trade_date.max().date()}")

    # 2) 指数成交额面板（流动性/情绪特征）
    amt = ch(f"""
        SELECT toString(trade_date) AS trade_date, symbol, sum(amount) AS amount
        FROM dwd.bar_daily
        WHERE asset_type = 'INDEX'
        GROUP BY trade_date, symbol ORDER BY symbol, trade_date
        {_QSET}
    """)
    (OUT / "index_amount.tsv").write_text(amt)

    # 3) 市场宽度（涨跌家数等）——小表，argMax 去重即可
    br = ch(f"""
        SELECT toString(trade_date) AS trade_date,
               argMax(n_equities, computed_at) AS n_equities,
               argMax(n_advancers, computed_at) AS n_advancers,
               argMax(n_decliners, computed_at) AS n_decliners,
               argMax(n_unchanged, computed_at) AS n_unchanged,
               argMax(n_limit_up, computed_at) AS n_limit_up,
               argMax(n_limit_down, computed_at) AS n_limit_down,
               argMax(pct_above_ma20, computed_at) AS pct_above_ma20,
               argMax(pct_above_ma60, computed_at) AS pct_above_ma60,
               argMax(median_ret_1d, computed_at) AS median_ret_1d,
               argMax(mean_ret_1d, computed_at) AS mean_ret_1d,
               argMax(cross_sec_vol, computed_at) AS cross_sec_vol,
               argMax(amount_total, computed_at) AS amount_total
        FROM ods.market_breadth
        GROUP BY trade_date ORDER BY trade_date
        {_QSET}
    """)
    (OUT / "market_breadth.tsv").write_text(br)
    b = pd.read_csv(OUT / "market_breadth.tsv", sep="\t")
    print(f"[breadth]       {len(b)} 行  {b.trade_date.min()}~{b.trade_date.max()}")

    # 4) 个股日频特征面板（横截面打分的输入）
    feat = ch(f"""
        SELECT toString(trade_date) AS trade_date, symbol,
               ret_1d, ret_5d, vol_20d, vol_60d, mom_20d, mom_60d,
               ma_dev_20, ma_dev_60, downside_vol_20d, max_drawdown_60d,
               corr_to_mkt_60d, vol_dispersion
        FROM dws.daily_features
        WHERE feature_version = 'real-feat-v1'
        ORDER BY symbol, trade_date
        {_QSET}
    """)
    (OUT / "stock_features.tsv").write_text(feat)
    f = pd.read_csv(OUT / "stock_features.tsv", sep="\t", parse_dates=["trade_date"])
    print(f"[stock_feat]    {f['symbol'].nunique()} 股 × {f['trade_date'].nunique()} 交易日 "
          f"= {len(f)} 行  {f.trade_date.min().date()}~{f.trade_date.max().date()}")

    # 5) 个股收益矩阵（用于横截面因子的前瞻收益评估）
    ret = ch(f"""
        SELECT toString(trade_date) AS trade_date, symbol, close
        FROM dwd.bar_daily
        WHERE asset_type = 'EQUITY'
        ORDER BY symbol, trade_date
        {_QSET}
    """)
    (OUT / "stock_close.tsv").write_text(ret)
    s = pd.read_csv(OUT / "stock_close.tsv", sep="\t", parse_dates=["trade_date"])
    print(f"[stock_close]   {s['symbol'].nunique()} 股 × {s['trade_date'].nunique()} 交易日 "
          f"= {len(s)} 行  {s.trade_date.min().date()}~{s.trade_date.max().date()}")

    # 6) 宏观指标（低频，用于状态解释层）
    mac = ch(f"""
        SELECT toString(period_end) AS period_end, indicator_code,
               argMax(indicator_name, ingested_at) AS indicator_name,
               toString(argMax(value, ingested_at)) AS value,
               argMax(frequency, ingested_at) AS frequency
        FROM ods.macro_indicator
        GROUP BY indicator_code, period_end
        ORDER BY indicator_code, period_end
        {_QSET}
    """)
    (OUT / "macro.tsv").write_text(mac)
    m = pd.read_csv(OUT / "macro.tsv", sep="\t")
    print(f"[macro]         {m['indicator_code'].nunique()} 指标 × {len(m)} 行")


if __name__ == "__main__":
    main()