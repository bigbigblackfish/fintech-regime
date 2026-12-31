#!/usr/bin/env python3
"""D1 备源采集：只补主表缺失的 (symbol, trade_date)，写影子表 ods.market_bar_backup。

零侵入（docs/17 G1–G3）：
- 不 import 任何 collect_mcp_* / mcp_* 模块，不改 pipeline_task1 与 adapters；
- 不写主表 ods.market_bar，提升只经 promote_backup.py 白名单步骤；
- 下游零改动：产出统一模型 Bar，复用 adapters.bar_ods_row 组装贴源行。

增量基准（docs/17 §1.5 的硬性要求）：
- 股票显式按 target='HS300;STAR50' 读水位，绝不用 ALL 行（会被指数撑高，
  把缺口静默算成零）；
- 「应有交易日」来自深交所在线日历，不是库内 dim_calendar（停在 2026-09-30）；
- 每个标的再按自己的 max(trade_date) 收窄缺口下界。

单位与口径（2026-10-08 实测对齐主表 000001.SZ）：
- 价格不复权（腾讯尾参留空取 day 序列；请求 qfq 会拿到前复权价，与主表 raw 对不上）；
- volume 换算到股（腾讯 K 线为手 ×100；新浪直接给股）；
- amount 仅最新交易日可从快照反推，历史日记 0；turnover_rate 恒 0；adj_factor 恒 1。

用法（在项目根目录）：
  python deploy/seed/backup/collect_backup_market.py --dry-run   # 只打印缺口
  python deploy/seed/backup/collect_backup_market.py             # 采集入影子表
  python deploy/seed/backup/collect_backup_market.py --promote   # 采集后立即提升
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
from core.history_window import DEFAULT_HISTORY_MONTHS, history_start  # noqa: E402
from core.backup_feed.base import AssetSpec, plan_symbol_gaps  # noqa: E402
from core.backup_feed.http import HttpError, HttpClient  # noqa: E402
from core.backup_feed.quality import validate_bar  # noqa: E402
from core.backup_feed.registry import AllSourcesFailed, SourceRouter  # noqa: E402
from core.backup_feed.szse import SzseCalendarSource  # noqa: E402
from update_orchestrator import ch, close_batch, mysql, new_batch  # noqa: E402

DATASET = "ods.market_bar"
EQUITY_WM_TARGET = "HS300;STAR50"   # 股票水位 target（docs/17 §1.5：绝不用 ALL 行）
SHADOW_TABLE = "ods.market_bar_backup"
SHADOW_DDL = ROOT / "deploy" / "clickhouse" / "10_backup_tables.sql"

INSERT_COLUMNS = [
    "symbol", "trade_date", "open", "high", "low", "close", "volume",
    "amount", "turnover_rate", "adj_factor", "available_at", "source",
    "data_class", "quality_flags", "is_real", "asset_type", "lineage_key",
]


def ensure_shadow_table() -> None:
    ch(SHADOW_DDL.read_text(encoding="utf-8"))


def equity_watermark() -> date | None:
    """显式按 target 读股票水位。不传 target 的默认分支排序键不确定，禁止走。"""
    raw = mysql(
        "SELECT DATE_FORMAT(last_period_end,'%Y-%m-%d'), status FROM ingestion_watermark "
        f"WHERE dataset='{DATASET}' AND target='{EQUITY_WM_TARGET}' LIMIT 1",
        True,
    ).strip()
    parts = raw.split("\t")
    if not raw or len(parts) < 2 or parts[1] != "OK" or parts[0] == "NONE":
        return None
    return date.fromisoformat(parts[0])


def equity_symbols() -> list[str]:
    raw = mysql(
        "SELECT symbol FROM dim_instrument WHERE asset_type='EQUITY' ORDER BY symbol",
        True,
    )
    return [line for line in raw.splitlines() if line.strip()]


def _sql_str(value: str) -> str:
    return "'" + str(value).replace("\\", "\\\\").replace("'", "\\'") + "'"


def per_symbol_latest(symbols: list[str], floor: date) -> dict[str, date | None]:
    """只读窗口内这些代码的最新交易日。清单为空时不查库。"""
    latest: dict[str, date | None] = {s: None for s in symbols}
    if not symbols:
        return latest
    lit = ",".join(_sql_str(s) for s in symbols)
    raw = ch(
        "SELECT symbol, toString(max(trade_date)) FROM ods.market_bar "
        f"WHERE is_real=1 AND asset_type='EQUITY' AND trade_date >= '{floor.isoformat()}' "
        f"AND symbol IN ({lit}) GROUP BY symbol"
    )
    for line in raw.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2 and parts[0] in latest and parts[1]:
            latest[parts[0]] = date.fromisoformat(parts[1])
    return latest


def shadow_insert(rows: list[dict]) -> int:
    if not rows:
        return 0
    present = {line.split("\t", 1)[0].strip()
               for line in ch(f"DESCRIBE TABLE {SHADOW_TABLE}").splitlines() if line}
    cols = [c for c in INSERT_COLUMNS if c in present]
    body = "\n".join(
        "\t".join(str(row[c]) for c in cols) for row in rows
    )
    ch(f"INSERT INTO {SHADOW_TABLE} ({','.join(cols)}) FORMAT TabSeparated\n{body}")
    return len(rows)


def collect(*, asset: str, start: date | None, end: date | None,
            limit: int | None, dry_run: bool,
            months: int = DEFAULT_HISTORY_MONTHS) -> int:
    if asset != "EQUITY":
        print(f"[refuse] P1 只做 EQUITY；{asset} 的单位/复权/日历口径未验证"
              f"（docs/17 §1.5），先不做。")
        return 2

    symbols = equity_symbols()
    wm = equity_watermark()
    # 用上海时区的「今天」。容器系统时区是 UTC，午夜前后会差一天。
    now_sh = datetime.now(ZoneInfo("Asia/Shanghai"))
    floor = history_start(now_sh.date(), months)
    print(f"[info] 股票 {len(symbols)} 个标的；水位 {EQUITY_WM_TARGET} = {wm}；"
          f"行情查询自 {floor.isoformat()} 起")

    baseline = start or (wm + timedelta(days=1) if wm else floor)
    if baseline < floor:
        baseline = floor
    calendar = SzseCalendarSource(client=HttpClient())
    trading_days = calendar.trading_days(baseline, now_sh.date())
    # 当日 15:00 收盘前，当天日线尚不可得，不算「应有交易日」
    # （docs/17 R4：日线 available_at 为当日 15:00）。缺了这条时，午夜运行会把
    # 当天算进缺口，329 个标的全源失败、制造一笔 PARTIAL 噪声批次。
    if trading_days and trading_days[-1] == now_sh.date() and now_sh.time() < dtime(15, 0):
        trading_days = trading_days[:-1]
    if not trading_days:
        print("[ok] 区间内没有交易日，无需补数")
        return 0
    window_end = end or trading_days[-1]
    trading_days = [d for d in trading_days if d <= window_end]

    latest = per_symbol_latest(symbols, floor)
    gaps = plan_symbol_gaps(symbols, latest, trading_days, baseline, window_end)
    todo = {s: days for s, days in gaps.items() if days}
    total_gap_rows = sum(len(v) for v in todo.values())
    print(f"[info] 缺口区间 {trading_days[0]} ~ {trading_days[-1]}，"
          f"{len(todo)}/{len(symbols)} 个标的共 {total_gap_rows} 行待补")
    if limit:
        todo = dict(list(todo.items())[:limit])
        print(f"[info] --limit 生效，只采前 {len(todo)} 个标的")

    if dry_run:
        for symbol, days in list(todo.items())[:10]:
            print(f"[dry] {symbol}: {days}")
        if len(todo) > 10:
            print(f"[dry] ... 其余 {len(todo) - 10} 个标的信息略")
        return 0

    ensure_shadow_table()
    # ingestion_batch.mode 是枚举（FULL/INCREMENTAL/ROLLBACK/DRY_RUN），
    # 备源补缺走 INCREMENTAL，批次 message 里写明是 backup 链路。
    bid = new_batch("INCREMENTAL", "backup-runner", "manual")

    router = SourceRouter(client=HttpClient())
    shadow_rows: list[dict] = []
    ok_symbols = flagged = failed = 0
    for i, (symbol, days) in enumerate(todo.items(), 1):
        spec = AssetSpec(symbol=symbol, asset_type="EQUITY",
                         start=days[0], end=days[-1])
        try:
            source_key, rows = router.fetch_bars(spec)
        except (AllSourcesFailed, HttpError) as exc:
            failed += 1
            print(f"[fail] ({i}/{len(todo)}) {symbol}: {exc}")
            continue
        want = set(days)
        matched = {r["trade_date"] for r in rows if r["trade_date"] in want}
        missing = want - matched
        if missing:
            print(f"[warn] {symbol} 仍缺 {sorted(missing)}（源没给这些日）")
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
                "asset_type": "EQUITY",
                "source": f"BACKUP_{source_key.upper()}",
                # available_at 由我方规则生成（docs/17 R4）：日线为当日 15:00
                "available_at": f"{row['trade_date']} 15:00:00",
            }
            bar = quote_row_to_bar(record)
            ods = bar_ods_row(
                bar, amount=row.get("amount") or 0,
                turnover_rate=0, adj_factor=1, adj_mode="raw",
                lineage_key=f"backup:{source_key}:{symbol}",
            )
            ods["quality_flags"] = flags
            shadow_rows.append(ods)
        ok_symbols += 1
        if i % 50 == 0:
            print(f"[info] 进度 {i}/{len(todo)}，熔断状态 {router.states()}")

    written = shadow_insert(shadow_rows)
    close_batch(bid, "SUCCEEDED" if not failed else "PARTIAL",
                rows_in=total_gap_rows, rows_written=written,
                rows_rejected=flagged,
                message=(f"backup链路补缺 EQUITY：{ok_symbols} 标的入影子表 {written} 行，"
                         f"质量闸标记 {flagged} 行，{failed} 标的全源失败"))
    print(f"[ok] 影子表写入 {written} 行（标的 {ok_symbols}，"
          f"质量标记 {flagged}，全源失败 {failed}）；批次 {bid}")
    if failed:
        return 1
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="备源采集：补主表缺失的 EQUITY 行情")
    ap.add_argument("--asset", default="EQUITY",
                    help="P1 只支持 EQUITY（默认）")
    ap.add_argument("--months", type=int, default=DEFAULT_HISTORY_MONTHS,
                    help="查询最近几个月，默认 12，最大 36")
    ap.add_argument("--start", help="覆盖水位下界 YYYY-MM-DD，不会早于 36 个月")
    ap.add_argument("--end", help="覆盖区间上界 YYYY-MM-DD（默认最近一个交易日）")
    ap.add_argument("--limit", type=int, help="只采前 N 个标的（调试用）")
    ap.add_argument("--dry-run", action="store_true", help="只打印缺口，不采集")
    ap.add_argument("--promote", action="store_true",
                    help="采集后立即执行 promote_backup.py（默认关闭，分步可控）")
    args = ap.parse_args()

    start = date.fromisoformat(args.start) if args.start else None
    end = date.fromisoformat(args.end) if args.end else None
    rc = collect(asset=args.asset, start=start, end=end,
                 limit=args.limit, dry_run=args.dry_run, months=args.months)
    if rc == 0 and args.promote:
        import promote_backup
        rc = promote_backup.main(["--yes"])
    return rc


if __name__ == "__main__":
    raise SystemExit(main())