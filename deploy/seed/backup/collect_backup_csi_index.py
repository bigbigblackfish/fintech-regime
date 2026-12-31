#!/usr/bin/env python3
"""三支中证 .CSI 指数腾讯备链补位（2026-12-21 排查定案，docs/38 指数链兜底）。

背景：000922.CSI 中证红利 / 000919.CSI 300价值 / 000998.CSI 中证TMT
自 10-12 .CSI 后缀迁移后仅 WIND wind-index 可服务，12-08 起 WIND 网关故障断流
（gangtise 不认 .CSI，天软指数工具实测服务端空结果）。实测腾讯公开 K 线三支全部承接。
取数与口径见 core/backup_feed/csi_index.py。

零侵入：写影子表 ods.market_bar_backup（source=BACKUP_TENCENT），提升只经
promote_backup.py 白名单步骤；挂在 backup_runner 的 csi_index 步（equity 步之前），
让 equity 步末尾的 --promote 一并提升。不写主表、不动主链。

用法（项目根）：
  python deploy/seed/backup/collect_backup_csi_index.py --dry-run
  python deploy/seed/backup/collect_backup_csi_index.py
  python deploy/seed/backup/collect_backup_csi_index.py --promote
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, datetime, time as dtime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "packages"))
sys.path.insert(0, str(ROOT / "deploy" / "seed" / "realdata"))

from core.adapters import bar_ods_row, quote_row_to_bar  # noqa: E402
from core.backup_feed.csi_index import CSI_INDEX, fetch_csi_kline  # noqa: E402
from core.backup_feed.http import HttpClient  # noqa: E402
from core.backup_feed.quality import validate_bar  # noqa: E402
from core.backup_feed.szse import SzseCalendarSource  # noqa: E402
from update_orchestrator import ch, close_batch, mysql, new_batch  # noqa: E402

SHADOW_TABLE = "ods.market_bar_backup"
SHADOW_DDL = ROOT / "deploy" / "clickhouse" / "10_backup_tables.sql"

INSERT_COLUMNS = [
    "symbol", "trade_date", "open", "high", "low", "close", "volume",
    "amount", "turnover_rate", "adj_factor", "available_at", "source",
    "data_class", "quality_flags", "is_real", "asset_type", "lineage_key",
]


def ensure_shadow_table() -> None:
    ch(SHADOW_DDL.read_text(encoding="utf-8"))


def _sql_str(value: str) -> str:
    return "'" + str(value).replace("\\", "\\\\").replace("'", "\\'") + "'"


def symbol_latest(symbol: str) -> date | None:
    raw = ch(
        "SELECT toString(max(trade_date)) FROM ods.market_bar "
        f"WHERE is_real=1 AND symbol={_sql_str(symbol)}"
    ).strip()
    return date.fromisoformat(raw) if raw else None


def _shadow_insert(rows: list[dict]) -> int:
    if not rows:
        return 0
    present = {line.split("\t", 1)[0].strip()
               for line in ch(f"DESCRIBE TABLE {SHADOW_TABLE}").splitlines() if line}
    cols = [c for c in INSERT_COLUMNS if c in present]
    body = "\n".join("\t".join(str(row[c]) for c in cols) for row in rows)
    ch(f"INSERT INTO {SHADOW_TABLE} ({','.join(cols)}) FORMAT TabSeparated\n{body}")
    return len(rows)


def collect(*, dry_run: bool) -> int:
    now_sh = datetime.now(ZoneInfo("Asia/Shanghai"))
    calendar = SzseCalendarSource(client=HttpClient())
    client = HttpClient()
    plan: list[tuple[str, str, str, list[date]]] = []
    for code, symbol, name in CSI_INDEX:
        latest = symbol_latest(symbol)
        baseline = (latest + timedelta(days=1)) if latest else (now_sh.date() - timedelta(days=45))
        days = calendar.trading_days(baseline, now_sh.date())
        # 当日 15:00 收盘前，当天日线尚不可得，不算缺口（与 equity 备链同规则）。
        if days and days[-1] == now_sh.date() and now_sh.time() < dtime(15, 0):
            days = days[:-1]
        todo = [d for d in days if latest is None or d > latest]
        print(f"[info] {symbol} {name}：库内最新 {latest}，缺口 {len(todo)} 天"
              + (f"（{todo[0]} ~ {todo[-1]}）" if todo else ""))
        if todo:
            plan.append((code, symbol, name, todo))
    if not plan:
        print("[ok] 三支 .CSI 指数无缺口")
        return 0
    if dry_run:
        return 0

    ensure_shadow_table()
    bid = new_batch("INCREMENTAL", "backup-runner", "csi-index")
    shadow_rows: list[dict] = []
    flagged = failed = 0
    for code, symbol, name, todo in plan:
        want = set(todo)
        try:
            rows = fetch_csi_kline(client, code, todo[0], todo[-1])
        except Exception as exc:  # noqa: BLE001 — 单支失败不拖垮其余
            failed += 1
            print(f"[fail] {symbol} {name}: {exc}")
            continue
        matched = {r["trade_date"] for r in rows if r["trade_date"] in want}
        missing = want - matched
        if missing:
            print(f"[warn] {symbol} {name} 仍缺 {sorted(missing)}（源没给这些日）")
        for row in rows:
            if row["trade_date"] not in want:
                continue
            flags, reason = validate_bar(row)
            if flags:
                flagged += 1
                print(f"[gate] {symbol} {row['trade_date']} quality_flags={flags} {reason}")
            record = {
                "symbol": symbol,
                "trade_date": row["trade_date"].isoformat(),
                "open": row["open"], "high": row["high"],
                "low": row["low"], "close": row["close"],
                "volume": row["volume"],
                "asset_type": "INDEX",
                "source": "BACKUP_TENCENT",
                "available_at": f"{row['trade_date']} 15:00:00",
            }
            bar = quote_row_to_bar(record)
            ods = bar_ods_row(
                bar, amount=row["amount"], turnover_rate=0, adj_factor=1,
                adj_mode="raw", lineage_key=f"backup:tencent-kline:{symbol}",
            )
            ods["quality_flags"] = flags
            shadow_rows.append(ods)

    written = _shadow_insert(shadow_rows)
    close_batch(bid, "SUCCEEDED" if not failed else "PARTIAL",
                rows_in=sum(len(t[3]) for t in plan), rows_written=written,
                rows_rejected=flagged,
                message=(f"三支 .CSI 指数腾讯补位：入影子表 {written} 行，"
                         f"质量标记 {flagged} 行，{failed} 支失败"))
    print(f"[ok] 影子表写入 {written} 行；批次 {bid}")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="三支中证 .CSI 指数腾讯备链补位")
    ap.add_argument("--dry-run", action="store_true", help="只打印缺口，不采集")
    ap.add_argument("--promote", action="store_true",
                    help="采集后立即执行 promote_backup.py（默认关闭，分步可控）")
    args = ap.parse_args(argv)
    rc = collect(dry_run=args.dry_run)
    if rc == 0 and args.promote and not args.dry_run:
        import promote_backup
        rc = promote_backup.main(["--yes"]) or rc
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
