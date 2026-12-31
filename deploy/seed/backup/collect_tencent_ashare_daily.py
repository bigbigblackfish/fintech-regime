#!/usr/bin/env python3
"""全市场沪深 A 股：同步名单 + 腾讯日频快照入库（docs/19 P0）。

名单：东财公开列表（腾讯排行接口不可用）。
行情：腾讯 qt.gtimg.cn 批量快照 → 影子表 ods.market_bar_backup → 可选迁入。

用法（项目根）：
  python deploy/seed/backup/collect_tencent_ashare_daily.py --sync-universe
  python deploy/seed/backup/collect_tencent_ashare_daily.py --snapshot
  python deploy/seed/backup/collect_tencent_ashare_daily.py --snapshot --promote
  python deploy/seed/backup/collect_tencent_ashare_daily.py --snapshot --limit 200
"""
from __future__ import annotations

import argparse
import ssl
import sys
import time
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import certifi

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "packages"))
sys.path.insert(0, str(ROOT / "deploy" / "seed" / "realdata"))

from core.adapters import bar_ods_row, quote_row_to_bar  # noqa: E402
from core.backup_feed.ashare_list import AShareRow, fetch_ashare_universe  # noqa: E402
from core.backup_feed.quality import validate_bar  # noqa: E402
from update_orchestrator import ch, close_batch, mysql, new_batch  # noqa: E402

SHADOW_TABLE = "ods.market_bar_backup"
SHADOW_DDL = ROOT / "deploy" / "clickhouse" / "10_backup_tables.sql"
QT_URL = "https://qt.gtimg.cn/q={codes}"
BATCH = 80
_CTX = ssl.create_default_context(cafile=certifi.where())

INSERT_COLUMNS = [
    "symbol", "trade_date", "open", "high", "low", "close", "volume",
    "amount", "turnover_rate", "adj_factor", "available_at", "source",
    "data_class", "quality_flags", "is_real", "asset_type", "lineage_key",
]


def ensure_shadow_table() -> None:
    ch(SHADOW_DDL.read_text(encoding="utf-8"))


def _http_get(url: str) -> bytes:
    from urllib.request import Request, urlopen
    req = Request(url, headers={"User-Agent": "Mozilla/5.0"})
    return urlopen(req, timeout=45, context=_CTX).read()


def sync_universe(*, dry_run: bool) -> int:
    rows = fetch_ashare_universe()
    print(f"[info] 沪深 A 股名单 {len(rows)} 只")
    if dry_run:
        for r in rows[:8]:
            print(f"[dry] {r.symbol}\t{r.name}")
        return 0
    # 列与 deploy/mysql/init/02_realdata_schema.sql 对齐；不删指数等非 EQUITY 行
    values = []
    for r in rows:
        name = r.name.replace("\\", "\\\\").replace("'", "''")
        sec = r.symbol.split(".")[0]
        exchange = r.symbol.split(".")[1]
        values.append(
            f"('{r.symbol}','{sec}','{exchange}','{name}','EQUITY','PUBLIC')"
        )
    chunk = 200
    written = 0
    for i in range(0, len(values), chunk):
        part = values[i:i + chunk]
        sql = (
            "INSERT INTO dim_instrument "
            "(symbol, sec_code, exchange, name, asset_type, data_class) VALUES "
            + ",".join(part)
            + " ON DUPLICATE KEY UPDATE name=VALUES(name), asset_type='EQUITY', "
            "sec_code=VALUES(sec_code), exchange=VALUES(exchange), data_class='PUBLIC'"
        )
        mysql(sql)
        written += len(part)
        print(f"[info] dim_instrument upsert {written}/{len(values)}")
    print(f"[ok] 名单已同步 {written} 行")
    return 0


def _parse_qt_line(line: str) -> dict | None:
    if "=" not in line or "pv_none_match" in line:
        return None
    head, _, payload = line.partition("=")
    code = head.strip().replace("v_", "")
    payload = payload.strip().strip(";").strip('"')
    if not payload:
        return None
    f = payload.split("~")
    if len(f) < 37:
        return None
    try:
        ts = str(f[30])
        trade = date(int(ts[0:4]), int(ts[4:6]), int(ts[6:8]))
        prev = float(f[4])
        last = float(f[3])
        open_ = float(f[5])
        high = float(f[33])
        low = float(f[34])
        vol_lot = float(f[36])
        amount_wan = float(f[37]) if len(f) > 37 and f[37] not in ("", "-") else 0.0
    except (ValueError, IndexError):
        return None
    if last <= 0 or prev <= 0:
        return None
    # 代码 → 标准码
    if code.startswith("sh") and code[2:].isdigit():
        symbol = f"{code[2:]}.SH"
    elif code.startswith("sz") and code[2:].isdigit():
        symbol = f"{code[2:]}.SZ"
    else:
        return None
    return {
        "symbol": symbol,
        "trade_date": trade,
        "open": open_ if open_ > 0 else last,
        "high": high if high > 0 else last,
        "low": low if low > 0 else last,
        "close": last,
        "prev_close": prev,
        "volume": round(vol_lot * 100),
        "amount": amount_wan * 10000.0,
        "name": f[1],
        "pct_chg": float(f[32]) if f[32] not in ("", "-") else None,
    }


def fetch_snapshots(universe: list[AShareRow], *, pause_s: float = 0.4) -> list[dict]:
    out: list[dict] = []
    for i in range(0, len(universe), BATCH):
        chunk = universe[i:i + BATCH]
        codes = ",".join(r.tencent_code for r in chunk)
        body = _http_get(QT_URL.format(codes=codes)).decode("gbk", errors="ignore")
        for line in body.splitlines():
            row = _parse_qt_line(line)
            if row:
                out.append(row)
        print(f"[info] 快照进度 {min(i + BATCH, len(universe))}/{len(universe)} "
              f"累计有效 {len(out)}")
        time.sleep(pause_s)
    return out


def shadow_insert(rows: list[dict]) -> int:
    if not rows:
        return 0
    present = {line.split("\t", 1)[0].strip()
               for line in ch(f"DESCRIBE TABLE {SHADOW_TABLE}").splitlines() if line}
    cols = [c for c in INSERT_COLUMNS if c in present]
    body = "\n".join("\t".join(str(row[c]) for c in cols) for row in rows)
    ch(f"INSERT INTO {SHADOW_TABLE} ({','.join(cols)}) FORMAT TabSeparated\n{body}")
    return len(rows)


def snapshot_to_shadow(*, limit: int | None, dry_run: bool) -> int:
    universe = fetch_ashare_universe()
    if limit:
        universe = universe[:limit]
        print(f"[info] --limit 生效，只采 {len(universe)} 只")
    print(f"[info] 准备快照 {len(universe)} 只")
    if dry_run:
        return 0

    snaps = fetch_snapshots(universe)
    if not snaps:
        print("[fail] 快照 0 行")
        return 1

    # 多数行应落在同一交易日
    by_day: dict[date, int] = {}
    for s in snaps:
        by_day[s["trade_date"]] = by_day.get(s["trade_date"], 0) + 1
    main_day = max(by_day, key=by_day.get)
    print(f"[info] 主交易日 {main_day} 行数 {by_day[main_day]}；分日分布 {by_day}")

    ensure_shadow_table()
    bid = new_batch("INCREMENTAL", "backup-runner", "manual")
    shadow_rows: list[dict] = []
    flagged = 0
    for s in snaps:
        if s["trade_date"] != main_day:
            continue
        record = {
            "symbol": s["symbol"],
            "trade_date": s["trade_date"].isoformat(),
            "open": s["open"], "high": s["high"], "low": s["low"], "close": s["close"],
            "volume": s["volume"],
            "asset_type": "EQUITY",
            "source": "BACKUP_TENCENT",
            "available_at": f"{s['trade_date']} 15:00:00",
        }
        flags, reason = validate_bar({
            "trade_date": s["trade_date"],
            "open": s["open"], "high": s["high"], "low": s["low"], "close": s["close"],
            "volume": s["volume"], "amount": s["amount"],
        })
        if flags:
            flagged += 1
        bar = quote_row_to_bar(record)
        ods = bar_ods_row(
            bar, amount=s["amount"], turnover_rate=0, adj_factor=1, adj_mode="raw",
            lineage_key=f"backup:tencent-snap:{s['symbol']}",
        )
        ods["quality_flags"] = flags
        shadow_rows.append(ods)

    written = shadow_insert(shadow_rows)
    close_batch(
        bid, "SUCCEEDED",
        rows_in=len(snaps), rows_written=written, rows_rejected=flagged,
        message=(f"腾讯全市场快照 {main_day}：影子表 {written} 行，"
                 f"质量标记 {flagged}；名单源东财、行情腾讯"),
    )
    print(f"[ok] 影子表写入 {written} 行；批次 {bid}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="全市场 A 股名单同步 + 腾讯日频快照")
    ap.add_argument("--sync-universe", action="store_true", help="同步 dim_instrument")
    ap.add_argument("--snapshot", action="store_true", help="拉取腾讯快照入影子表")
    ap.add_argument("--promote", action="store_true", help="快照后执行白名单迁入")
    ap.add_argument("--limit", type=int, help="只处理前 N 只（调试）")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    if not args.sync_universe and not args.snapshot:
        ap.error("请指定 --sync-universe 和/或 --snapshot")

    rc = 0
    if args.sync_universe:
        rc = sync_universe(dry_run=args.dry_run) or rc
    if args.snapshot and rc == 0:
        rc = snapshot_to_shadow(limit=args.limit, dry_run=args.dry_run) or rc
    if args.promote and rc == 0 and not args.dry_run:
        import promote_backup
        rc = promote_backup.main(["--yes"])
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
