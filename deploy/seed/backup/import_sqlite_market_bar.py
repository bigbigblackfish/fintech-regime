#!/usr/bin/env python3
"""把本地 SQLite 备用行情中、正式表五年窗口内的日线补进 ods.market_bar。

窗口：交易日 >= 2021-01-01，到 2026-10-10。
ods.market_bar 的 TTL 是 6 年，2021-01-01 的行在 2026-10 仍保留。

规则：
- 代码补成 000001.SZ / 600000.SH / 920765.BJ。0/2/3 深市，6/9 沪市，北交所 .BJ。
- 只补正式表还没有的 (symbol, trade_date)。已有行（含冈底斯）不更新。
- 开高低收必须为正，且高低价包住开盘和收盘。否则不入库。
- 可得时刻写成交易日 15:00:00。复权因子 1，换手率 0，is_real=1，资产类别 EQUITY。
- 沪深文件的成交量、成交额按源值写入。北交所这两列口径不同，写入 0。
- 同一批新行同时写入 dwd.bar_daily。行情查询读的是明细表。

用法（仓库根目录，栈已启动）：
  python deploy/seed/backup/import_sqlite_market_bar.py
"""
from __future__ import annotations

import os
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SQLITE = ROOT / "db" / "quotation.sqlite"
ENV = ROOT / ".env"
CH_URL = os.environ.get("CH_HTTP", "http://127.0.0.1:8123").rstrip("/") + "/"

WINDOW_START = date(2021, 1, 1)
WINDOW_END = date(2026, 10, 10)
BATCH = 15_000

OHLC_OK = """
  OpenPrice > 0 AND MaxPrice > 0 AND MinPrice > 0 AND ClosePrice > 0
  AND MaxPrice >= MinPrice
  AND ClosePrice <= MaxPrice AND ClosePrice >= MinPrice
  AND OpenPrice <= MaxPrice AND OpenPrice >= MinPrice
"""


def load_env() -> dict[str, str]:
    out: dict[str, str] = {}
    for line in ENV.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        out[key.strip()] = value.strip()
    return out


def ch(sql: str, body: bytes | None = None) -> str:
    user = os.environ["CH_USER"]
    password = os.environ["CH_PASSWORD"]
    url = CH_URL + "?" + urllib.parse.urlencode({"query": sql})
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "X-ClickHouse-User": user,
            "X-ClickHouse-Key": password,
        },
    )
    last_err: Exception | None = None
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=300) as resp:
                text = resp.read().decode("utf-8", "replace")
            break
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")
            raise SystemExit(f"ClickHouse 失败: {detail[:500]}") from exc
        except urllib.error.URLError as exc:
            last_err = exc
            if attempt == 3:
                raise SystemExit(f"ClickHouse 连接失败: {exc}") from exc
            time.sleep(5 * (attempt + 1))
    else:
        raise SystemExit(f"ClickHouse 连接失败: {last_err}")
    if text.startswith("Code:") or text.startswith("Exception"):
        raise SystemExit(f"ClickHouse 失败: {text[:500]}")
    return text


def num(value: float) -> str:
    return f"{float(value):.4f}"


def to_symbol(code: str, board: str) -> str | None:
    code = str(code).strip()
    if len(code) != 6 or not code.isdigit():
        return None
    if board == "bse":
        return f"{code}.BJ"
    head = code[0]
    if head in "023":
        return f"{code}.SZ"
    if head in "69":
        return f"{code}.SH"
    return None


def existing_keys() -> set[str]:
    keys: set[str] = set()
    for table in ("ods.market_bar", "dwd.bar_daily"):
        raw = ch(f"SELECT symbol, toString(trade_date) FROM {table}")
        for line in raw.splitlines():
            if "\t" not in line:
                continue
            symbol, day = line.split("\t", 1)
            keys.add(f"{symbol}|{day}")
    return keys


def months(start: date, end: date) -> list[tuple[date, date]]:
    spans: list[tuple[date, date]] = []
    cursor = date(start.year, start.month, 1)
    while cursor <= end:
        if cursor.month == 12:
            nxt = date(cursor.year + 1, 1, 1)
        else:
            nxt = date(cursor.year, cursor.month + 1, 1)
        lo = start if cursor < start else cursor
        hi = end if nxt > end else date.fromordinal(nxt.toordinal() - 1)
        if lo <= hi:
            spans.append((lo, hi))
        cursor = nxt
    return spans


def flush(ods_rows: list[str], dwd_rows: list[str]) -> None:
    if not ods_rows:
        return
    ch(
        "INSERT INTO ods.market_bar "
        "(symbol, trade_date, open, high, low, close, volume, amount, turnover_rate, "
        "adj_factor, available_at, source, data_class, quality_flags, is_real, asset_type, lineage_key) "
        "SETTINGS max_insert_block_size=10000, max_memory_usage=150000000 "
        "FORMAT TabSeparated",
        ("\n".join(ods_rows) + "\n").encode(),
    )
    ch(
        "INSERT INTO dwd.bar_daily "
        "(symbol, trade_date, asset_type, open, high, low, close, volume, amount, "
        "available_at, source, data_class, quality_flags, lineage_key, is_real, value_kind) "
        "SETTINGS max_insert_block_size=10000, max_memory_usage=150000000 "
        "FORMAT TabSeparated",
        ("\n".join(dwd_rows) + "\n").encode(),
    )
    ods_rows.clear()
    dwd_rows.clear()


def main() -> None:
    env = load_env()
    os.environ["CH_USER"] = env["CH_USER"]
    os.environ["CH_PASSWORD"] = env["CH_PASSWORD"]
    if not SQLITE.is_file():
        raise SystemExit(f"找不到 {SQLITE}")

    before = ch(
        "SELECT argMax(close, ingested_at), argMax(volume, ingested_at), "
        "argMax(source, ingested_at) FROM ods.market_bar "
        "WHERE symbol='000001.SZ' AND trade_date='2026-09-30' "
        "GROUP BY symbol, trade_date "
        "SETTINGS max_memory_usage = 150000000, max_threads = 1 "
        "FORMAT TabSeparated"
    ).strip()
    print(f"导入前 000001.SZ 2026-09-30: {before or '无'}", flush=True)

    ch("SYSTEM DROP MARK CACHE")
    ch("SYSTEM DROP UNCOMPRESSED CACHE")
    have = existing_keys()
    print(f"正式表与明细表已有键 {len(have):,}", flush=True)

    db = sqlite3.connect(f"file:{SQLITE}?mode=ro", uri=True)
    ods_buf: list[str] = []
    dwd_buf: list[str] = []
    inserted = skipped = 0

    jobs = (
        (
            "quotation",
            "SQLITE_QUOTATION",
            f"""
            SELECT StockCode, BargainDate, OpenPrice, MaxPrice, MinPrice, ClosePrice,
                   BargainAmount, BargainSum
            FROM quotation
            WHERE BargainDate >= ? AND BargainDate <= ?
              AND substr(StockCode, 1, 1) IN ('0','2','3','6','9')
              AND {OHLC_OK}
            """,
            False,
        ),
        (
            "bse",
            "SQLITE_BSE",
            f"""
            SELECT StockCode, BargainDate, OpenPrice, MaxPrice, MinPrice, ClosePrice,
                   0, 0
            FROM quotation_bse
            WHERE BargainDate >= ? AND BargainDate <= ?
              AND {OHLC_OK}
            """,
            True,
        ),
    )

    for board, source, sql, zero_amount in jobs:
        for lo, hi in months(WINDOW_START, WINDOW_END):
            month_new = 0
            for code, day, opn, high, low, close, volume, amount in db.execute(sql, (lo.isoformat(), hi.isoformat())):
                symbol = to_symbol(code, board)
                if symbol is None:
                    continue
                key = f"{symbol}|{day}"
                if key in have:
                    skipped += 1
                    continue
                have.add(key)
                vol = "0" if zero_amount else num(volume or 0)
                amt = "0" if zero_amount else num(amount or 0)
                px = (num(opn), num(high), num(low), num(close))
                avail = f"{day} 15:00:00"
                lineage = f"sqlite:{board}:{symbol}"
                ods_buf.append(
                    "\t".join((
                        symbol, day, px[0], px[1], px[2], px[3], vol, amt,
                        "0", "1", avail, source, "PUBLIC", "0", "1", "EQUITY", lineage,
                    ))
                )
                dwd_buf.append(
                    "\t".join((
                        symbol, day, "EQUITY", px[0], px[1], px[2], px[3], vol, amt,
                        avail, source, "PUBLIC", "0", lineage, "1", "PRICE",
                    ))
                )
                inserted += 1
                month_new += 1
                if len(ods_buf) >= BATCH:
                    flush(ods_buf, dwd_buf)
            flush(ods_buf, dwd_buf)
            if month_new:
                print(f"  {source} {lo:%Y-%m}: 新增 {month_new:,}", flush=True)

    after = ch(
        "SELECT argMax(close, ingested_at), argMax(volume, ingested_at), "
        "argMax(source, ingested_at) FROM ods.market_bar "
        "WHERE symbol='000001.SZ' AND trade_date='2026-09-30' "
        "GROUP BY symbol, trade_date "
        "SETTINGS max_memory_usage = 150000000, max_threads = 1 "
        "FORMAT TabSeparated"
    ).strip()
    if before and after != before:
        raise SystemExit(f"已有行情被改写: 导入前 {before} 导入后 {after}")

    summary = ch(
        "SELECT source, count(), min(trade_date), max(trade_date), uniqExact(symbol) "
        "FROM ods.market_bar "
        "WHERE source IN ('SQLITE_QUOTATION','SQLITE_BSE') "
        "GROUP BY source ORDER BY source FORMAT TabSeparated"
    ).strip()
    print(f"新增 {inserted:,} 行，跳过已有键 {skipped:,}", flush=True)
    print(summary or "无新行", flush=True)
    print(f"导入后 000001.SZ 2026-09-30 仍为: {after}", flush=True)


if __name__ == "__main__":
    main()
