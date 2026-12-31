#!/usr/bin/env python3
"""一屏看板公开序列入库。

写入 LITE:* 到 ods.market_bar 与 dwd.bar_daily，沪深300 估值写入
MySQL ods_index_valuation_daily。已有 (symbol, trade_date) 不覆盖。
不写正式 000300.SH、中债 10 年与 JY:*。

用法（栈已启动，仓库根目录或 ingestion-worker）：
  python deploy/seed/backup/collect_lite_board.py --full
  python deploy/seed/backup/collect_lite_board.py
"""
from __future__ import annotations

import argparse
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "packages"))

from core.ingestion import connect_mysql  # noqa: E402
from core.lite_feed import (  # noqa: E402
    TZ,
    drop_open_cn_session,
    fetch_fred,
    fetch_futures,
    fetch_fx_snapshots,
    fetch_hs300,
    fetch_hs300_valuation,
    fetch_sina_bond,
    valuation_trade_date,
)

ENV_FILE = ROOT / ".env"
CH_URL = os.environ.get("CH_HTTP", "http://127.0.0.1:8123").rstrip("/") + "/"

SNAP_CODES = {
    "DINIW": "LITE:DXY",
    "fx_susdcny": "LITE:USDCNY",
    "fx_susdjpy": "LITE:USDJPY",
}


def load_env() -> dict[str, str]:
    out: dict[str, str] = {}
    if not ENV_FILE.is_file():
        return out
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        out[key.strip()] = value.strip().strip('"').strip("'")
    return out


def _env(name: str, file_env: dict[str, str]) -> str:
    return os.environ.get(name) or file_env.get(name) or ""


def mysql_url(file_env: dict[str, str]) -> str:
    if os.environ.get("MYSQL_URL"):
        return os.environ["MYSQL_URL"]
    user = _env("MYSQL_USER", file_env) or "regime"
    password = _env("MYSQL_PASSWORD", file_env)
    host = os.environ.get("MYSQL_HOST", "127.0.0.1")
    return f"mysql://{user}:{password}@{host}:3306/regime"


def ch(sql: str, body: bytes | None, file_env: dict[str, str]) -> str:
    user = _env("CH_USER", file_env)
    password = _env("CH_PASSWORD", file_env)
    if not user:
        raise RuntimeError("缺少 CH_USER")
    url = CH_URL + "?" + urllib.parse.urlencode({"query": sql})
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={"X-ClickHouse-User": user, "X-ClickHouse-Key": password},
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise RuntimeError(f"ClickHouse 失败: {detail[:400]}") from exc


def ch_quote(value: str) -> str:
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def num(value: float) -> str:
    text = f"{float(value):.6f}".rstrip("0").rstrip(".")
    return text or "0"


def load_existing(file_env: dict[str, str]) -> set[str]:
    """以明细表为准。贴源表是 ReplacingMergeTree，重复插入会留下较新版本。"""
    raw = ch(
        "SELECT symbol, toString(trade_date) FROM dwd.bar_daily "
        "WHERE startsWith(symbol, 'LITE:') FORMAT TabSeparated",
        None,
        file_env,
    )
    keys: set[str] = set()
    for line in raw.splitlines():
        if "\t" not in line:
            continue
        symbol, day = line.split("\t", 1)
        keys.add(f"{symbol}|{day[:10]}")
    return keys


def load_marks(conn) -> dict[str, str]:
    import pymysql.cursors

    with conn.cursor(pymysql.cursors.DictCursor) as cur:
        cur.execute(
            "SELECT target, last_period_end FROM ingestion_watermark "
            "WHERE dataset=%s AND target LIKE %s",
            ("ods.market_bar", "LITE:%"),
        )
        rows = cur.fetchall()
    marks: dict[str, str] = {}
    for row in rows:
        period = row["last_period_end"]
        marks[row["target"]] = period.isoformat() if period else ""
    return marks


def clamp_ohlc(row: dict) -> tuple[float, float, float, float] | None:
    close = float(row["c"])
    if close <= 0:
        return None
    open_ = float(row.get("o") or close)
    high = float(row.get("h") or close)
    low = float(row.get("l") or close)
    if open_ <= 0:
        open_ = close
    high = max(high, open_, close)
    low = min(low if low > 0 else close, open_, close)
    if low <= 0 or high < low:
        return None
    return open_, high, low, close


def yield_ohlc(close: float) -> tuple[float, float, float, float] | None:
    if close != close or close <= -5 or close >= 40 or close == 0:
        return None
    return close, close, close, close


def available_at(clock: str, trade: date, now: datetime) -> str:
    if clock == "cn_close":
        return f"{trade.isoformat()} 15:05:00.000"
    if clock == "cn_bond":
        return f"{trade.isoformat()} 18:00:00.000"
    if clock == "next_morning":
        nxt = trade + timedelta(days=1)
        return f"{nxt.isoformat()} 08:00:00.000"
    local = now.astimezone(TZ).replace(microsecond=0)
    return local.strftime("%Y-%m-%d %H:%M:%S.000")


def keep_row(symbol: str, day: str, have: set[str], marks: dict[str, str], full: bool) -> bool:
    if f"{symbol}|{day}" in have:
        return False
    watermark = marks.get(symbol) or ""
    if not full and watermark and day <= watermark:
        return False
    return True


def insert_bars(file_env: dict[str, str], ods_rows: list[str], dwd_rows: list[str]) -> None:
    if not ods_rows:
        return
    ch(
        "INSERT INTO ods.market_bar "
        "(symbol, trade_date, open, high, low, close, volume, amount, turnover_rate, "
        "adj_factor, available_at, source, data_class, quality_flags, is_real, asset_type, lineage_key) "
        "FORMAT TabSeparated",
        ("\n".join(ods_rows) + "\n").encode(),
        file_env,
    )
    ch(
        "INSERT INTO dwd.bar_daily "
        "(symbol, trade_date, asset_type, open, high, low, close, volume, amount, "
        "available_at, source, data_class, quality_flags, lineage_key, is_real, value_kind) "
        "FORMAT TabSeparated",
        ("\n".join(dwd_rows) + "\n").encode(),
        file_env,
    )


def write_bars(file_env, spec: dict, rows: list[dict], now: datetime, have: set[str]) -> int:
    ods_rows: list[str] = []
    dwd_rows: list[str] = []
    symbol = spec["symbol"]
    for row in rows:
        day = str(row["d"])[:10]
        ohlc = yield_ohlc(float(row["c"])) if spec["value_kind"] == "YIELD" else clamp_ohlc(row)
        if ohlc is None:
            continue
        open_, high, low, close = ohlc
        trade = date.fromisoformat(day)
        stamp = available_at(spec["clock"], trade, now)
        volume = num(float(row.get("v") or 0))
        lineage = f"lite|{spec['source']}|{symbol}|{day}"
        ods_rows.append("\t".join([
            symbol, day, num(open_), num(high), num(low), num(close), volume, "0", "0", "1",
            stamp, spec["source"], "PUBLIC", "0", "1", spec["asset_type"], lineage,
        ]))
        dwd_rows.append("\t".join([
            symbol, day, spec["asset_type"], num(open_), num(high), num(low), num(close),
            volume, "0", stamp, spec["source"], "PUBLIC", "0", lineage, "1", spec["value_kind"],
        ]))
        have.add(f"{symbol}|{day}")
    insert_bars(file_env, ods_rows, dwd_rows)
    return len(ods_rows)


def symbol_max(file_env, symbol: str) -> tuple[str, int]:
    raw = ch(
        "SELECT toString(max(trade_date)), count() FROM dwd.bar_daily "
        f"WHERE symbol = {ch_quote(symbol)} FORMAT TabSeparated",
        None,
        file_env,
    ).strip()
    if not raw or "\t" not in raw:
        return "", 0
    day, count = raw.split("\t", 1)
    if day in ("", "\\N", "1970-01-01") or not count or int(float(count)) == 0:
        return "", 0
    return day[:10], int(float(count))


def upsert_mark(conn, dataset: str, target: str, day: str, count: int, note: str) -> None:
    if not day:
        return
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO ingestion_watermark "
            "(dataset, target, last_period_end, last_run_at, row_count, status, note) "
            "VALUES (%s, %s, %s, NOW(), %s, 'OK', %s) "
            "ON DUPLICATE KEY UPDATE last_period_end=VALUES(last_period_end), "
            "last_run_at=NOW(), row_count=VALUES(row_count), status='OK', note=VALUES(note)",
            (dataset, target, day, count, note[:255]),
        )
    conn.commit()


def bar_specs() -> list[dict]:
    return [
        {
            "symbol": "LITE:HS300", "asset_type": "INDEX", "value_kind": "PRICE",
            "source": "PUBLIC_TENCENT", "clock": "cn_close", "session": "cn",
            "fetch": fetch_hs300,
        },
        {
            "symbol": "LITE:CN2Y", "asset_type": "BOND", "value_kind": "YIELD",
            "source": "PUBLIC_SINA", "clock": "cn_bond", "session": "",
            "fetch": lambda: fetch_sina_bond("CN2YT"),
        },
        {
            "symbol": "LITE:US10Y", "asset_type": "BOND", "value_kind": "YIELD",
            "source": "PUBLIC_FRED", "clock": "next_morning", "session": "",
            "fetch": lambda: fetch_fred("DGS10"),
        },
        {
            "symbol": "LITE:DTWEXBGS", "asset_type": "FX", "value_kind": "LEVEL",
            "source": "PUBLIC_FRED", "clock": "next_morning", "session": "",
            "fetch": lambda: fetch_fred("DTWEXBGS"),
        },
        {
            "symbol": "LITE:GC", "asset_type": "COMMODITY", "value_kind": "LEVEL",
            "source": "PUBLIC_SINA", "clock": "next_morning", "session": "",
            "fetch": lambda: fetch_futures("GC"),
        },
        {
            "symbol": "LITE:CAD", "asset_type": "COMMODITY", "value_kind": "LEVEL",
            "source": "PUBLIC_SINA", "clock": "next_morning", "session": "",
            "fetch": lambda: fetch_futures("CAD"),
        },
        {
            "symbol": "LITE:CL", "asset_type": "COMMODITY", "value_kind": "LEVEL",
            "source": "PUBLIC_SINA", "clock": "next_morning", "session": "",
            "fetch": lambda: fetch_futures("CL"),
        },
    ]


def collect_snapshots(now: datetime) -> list[tuple[dict, list[dict]]]:
    quotes = fetch_fx_snapshots()
    today = now.astimezone(TZ).date().isoformat()
    found = []
    for code, symbol in SNAP_CODES.items():
        quote = quotes.get(code)
        if not quote or quote.get("last") is None:
            raise RuntimeError(f"快照缺少 {code}")
        spec = {
            "symbol": symbol, "asset_type": "FX", "value_kind": "LEVEL",
            "source": "PUBLIC_SINA_SNAP", "clock": "snap", "session": "",
        }
        found.append((spec, [{"d": today, "c": quote["last"], "o": quote["last"],
                              "h": quote["last"], "l": quote["last"], "v": 0}]))
    return found


def collect_valuation(conn, now: datetime, full: bool) -> None:
    payload = fetch_hs300_valuation()
    if not payload:
        raise RuntimeError("蛋卷未返回沪深300 PE")
    trade = valuation_trade_date(payload.get("ts"), now)
    if trade is None:
        raise RuntimeError("蛋卷估值没有可用交易日")
    if not full:
        import pymysql.cursors
        with conn.cursor(pymysql.cursors.DictCursor) as cur:
            cur.execute(
                "SELECT last_period_end FROM ingestion_watermark "
                "WHERE dataset=%s AND target=%s",
                ("ods_index_valuation_daily", "SH000300"),
            )
            row = cur.fetchone()
        period = (row or {}).get("last_period_end")
        watermark = period.isoformat() if period else ""
        if watermark and trade.isoformat() <= watermark:
            print(f"valuation SH000300 skip {trade.isoformat()} <= {watermark}", flush=True)
            return
    with conn.cursor() as cur:
        cur.execute(
            "INSERT IGNORE INTO ods_index_valuation_daily "
            "(index_code, trade_date, pe, pb, pe_percentile, pb_percentile, roe, "
            "div_yield, bond_yield, source, available_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'PUBLIC_DANJUAN', %s)",
            (
                "SH000300", trade.isoformat(), payload["pe"], payload.get("pb"),
                payload.get("pe_percentile"), payload.get("pb_percentile"), payload.get("roe"),
                payload.get("div_yield"), payload.get("bond_yield"),
                f"{trade.isoformat()} 18:00:00.000",
            ),
        )
        written = cur.rowcount
    conn.commit()
    upsert_mark(
        conn, "ods_index_valuation_daily", "SH000300", trade.isoformat(), 1,
        "蛋卷沪深300估值",
    )
    print(f"valuation SH000300 {trade.isoformat()} pe={payload['pe']} inserted={written}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="一屏看板公开序列入库")
    parser.add_argument("--full", action="store_true", help="按深度回补缺口，仍不覆盖已有日期")
    args = parser.parse_args()
    file_env = load_env()
    now = datetime.now(TZ)
    conn = connect_mysql(mysql_url(file_env))
    failures: list[str] = []
    try:
        have = load_existing(file_env)
        marks = load_marks(conn)
        jobs: list[tuple[dict, list[dict]]] = []
        for spec in bar_specs():
            try:
                rows = spec["fetch"]()
                if spec["session"] == "cn":
                    rows = drop_open_cn_session(rows, now)
                jobs.append((spec, rows))
            except Exception as exc:  # noqa: BLE001
                failures.append(spec["symbol"])
                print(f"[!] {spec['symbol']}: {exc}", file=sys.stderr, flush=True)
        try:
            jobs.extend(collect_snapshots(now))
        except Exception as exc:  # noqa: BLE001
            failures.append("LITE:SNAP")
            print(f"[!] snapshots: {exc}", file=sys.stderr, flush=True)

        for spec, rows in jobs:
            symbol = spec["symbol"]
            fresh = [
                row for row in rows
                if keep_row(symbol, str(row["d"])[:10], have, marks, args.full)
            ]
            try:
                written = write_bars(file_env, spec, fresh, now, have)
                day, count = symbol_max(file_env, symbol)
                upsert_mark(conn, "ods.market_bar", symbol, day, count, spec["source"])
                print(
                    f"{symbol} fetched={len(rows)} insert={written} mx={day or '-'} n={count}",
                    flush=True,
                )
            except Exception as exc:  # noqa: BLE001
                failures.append(symbol)
                print(f"[!] {symbol} write: {exc}", file=sys.stderr, flush=True)

        try:
            collect_valuation(conn, now, args.full)
        except Exception as exc:  # noqa: BLE001
            failures.append("SH000300")
            print(f"[!] valuation: {exc}", file=sys.stderr, flush=True)

        raw = ch(
            "SELECT toString(max(trade_date)), count() FROM dwd.bar_daily "
            "WHERE startsWith(symbol, 'LITE:') FORMAT TabSeparated",
            None,
            file_env,
        ).strip()
        if raw and "\t" in raw:
            day, count = raw.split("\t", 1)
            if day and day != "\\N":
                upsert_mark(conn, "ods.market_bar", "LITE", day[:10], int(float(count)), "一屏公开序列")
    finally:
        conn.close()
    expected = len(bar_specs()) + 1
    if len(failures) >= expected:
        print(f"全部公开序列失败: {', '.join(failures)}", file=sys.stderr)
        return 1
    if failures:
        print(f"部分失败: {', '.join(failures)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
