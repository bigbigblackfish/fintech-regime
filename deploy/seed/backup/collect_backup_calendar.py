#!/usr/bin/env python3
"""D7 备源：用深交所在线日历补 dim_calendar 的缺口（docs/17 P1 第一步）。

背景：dim_calendar 由上证指数反推灌入，停在 2026-09-30 之后 0 行，
不能作为「应有交易日」的基准（docs/17 §1.4 实测）。本脚本：
1. 从深交所 monthList 拉整月日历（官方，is_source_derived=0）；
2. 只追加库内没有的日期，不改已有行；
3. 新增段沿用既有 trading_day_index 续编，并修正边界行的 next_trading_day；
4. 幂等：主键 cal_date + ON DUPLICATE KEY UPDATE，重复执行无副作用。

用法：
  python collect_backup_calendar.py                 # 补当前月与下月
  python collect_backup_calendar.py --month 2026-10
  python collect_backup_calendar.py --dry-run
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "packages"))
sys.path.insert(0, str(ROOT / "deploy" / "seed" / "realdata"))

from core.backup_feed.http import HttpClient  # noqa: E402
from core.backup_feed.szse import SzseCalendarSource  # noqa: E402
from update_orchestrator import mysql  # noqa: E402


def load_existing() -> list[tuple[date, int, int]]:
    """(cal_date, is_trading_day, trading_day_index)，按日期升序。"""
    raw = mysql(
        "SELECT DATE_FORMAT(cal_date,'%Y-%m-%d'), is_trading_day, "
        "IFNULL(trading_day_index, -1) FROM dim_calendar ORDER BY cal_date",
        True,
    )
    rows = []
    for line in raw.splitlines():
        parts = line.split("\t")
        if len(parts) >= 3 and parts[0]:
            rows.append((date.fromisoformat(parts[0]), int(parts[1]), int(parts[2])))
    return rows


def build_chain(dates: list[tuple[date, int]]) -> dict[date, dict]:
    """对一份按日期升序的 (date, is_trading) 全量序列，算每个日期的
    prev/next 交易日与 trading_day_index。index 由序列内第一个交易日从 0 编起，
    调用方负责把基线平移到已有链条的末尾。"""
    chain: dict[date, dict] = {}
    trading_seen: list[date] = []
    for cal, is_td in dates:
        if is_td:
            trading_seen.append(cal)
    for cal, is_td in dates:
        if is_td:
            idx = trading_seen.index(cal)  # 序列不大，index 足够
            prev = trading_seen[idx - 1] if idx > 0 else None
            nxt = trading_seen[idx + 1] if idx + 1 < len(trading_seen) else None
            chain[cal] = {"is_td": 1, "index": idx, "prev": prev, "next": nxt}
        else:
            prev = next((t for t in reversed(trading_seen) if t < cal), None)
            nxt = next((t for t in trading_seen if t > cal), None)
            chain[cal] = {"is_td": 0, "index": -1, "prev": prev, "next": nxt}
    return chain


def plan(existing: list[tuple[date, int, int]],
         new_days: list[dict]) -> tuple[list[dict], dict | None]:
    """合并已有日历与新月份 → (待插入行, 边界行修正或 None)。

    只追加新日期；index 基线 = 已有最后一个交易日的 index，续编不回改历史。
    """
    known = {row[0]: (row[1], row[2]) for row in existing}
    merged = [(row[0], row[1]) for row in existing]
    for item in new_days:
        if item["date"] not in known:
            merged.append((item["date"], 1 if item["is_trading"] else 0))
    merged.sort(key=lambda r: r[0])

    old_trading = [r[0] for r in existing if r[1] == 1]
    base = known[old_trading[-1]][1] if old_trading else -1

    chain = build_chain(merged)
    # build_chain 给合并序列里的交易日从 0 连续编号；已有行的存储 index 与
    # 其序列位置一致（09-30 = 725 = 第 726 个交易日）。因此平移量取
    # 「第一个新增交易日应得 base+1」与其原始序号之差，通常为 0。
    new_trading = [d for d, info in chain.items()
                   if d not in known and info["is_td"] == 1]
    first_new_td = new_trading[0] if new_trading else None
    if first_new_td:
        shift = (base + 1) - chain[first_new_td]["index"]
        for d in new_trading:
            chain[d]["index"] += shift

    inserts = []
    for cal, info in sorted(chain.items()):
        if cal in known:
            continue
        inserts.append({
            "cal_date": cal,
            "is_trading_day": info["is_td"],
            "trading_day_index": info["index"],
            "prev_trading_day": info["prev"],
            "next_trading_day": info["next"],
            "ym": f"{cal:%Y%m}",
            "day_of_week": cal.isoweekday(),
        })

    boundary = None
    if old_trading and first_new_td:
        last_old_td = old_trading[-1]
        boundary = {
            "cal_date": last_old_td,
            "next_trading_day": chain[last_old_td]["next"],
        }
    return inserts, boundary


def apply(inserts: list[dict], boundary: dict | None, *, dry_run: bool) -> None:
    if boundary:
        nxt = boundary["next_trading_day"]
        if dry_run:
            print(f"[dry] 边界修正 {boundary['cal_date']} next_trading_day → {nxt}")
        else:
            mysql(
                "UPDATE dim_calendar SET next_trading_day=%s, updated_at=NOW(3) "
                "WHERE cal_date=%s" % ("NULL" if not nxt else f"'{nxt}'",
                                       f"'{boundary['cal_date']}'")
            )
            print(f"[ok] 边界修正 {boundary['cal_date']} next_trading_day → {nxt}")

    if not inserts:
        print("[ok] dim_calendar 无缺口")
        return
    if dry_run:
        for row in inserts:
            tag = "交易日" if row["is_trading_day"] else "休市日"
            print(f"[dry] 追加 {row['cal_date']} {tag} index={row['trading_day_index']}")
        return

    def _d(v):
        return f"'{v}'" if v else "NULL"

    values = ",".join(
        "('%s', %d, %s, %s, %d, '%s', %d, NULL, 0)" % (
            row["cal_date"], row["is_trading_day"],
            _d(row["prev_trading_day"]), _d(row["next_trading_day"]),
            row["trading_day_index"], row["ym"], row["day_of_week"],
        )
        for row in inserts
    )
    mysql(
        "INSERT INTO dim_calendar (cal_date, is_trading_day, prev_trading_day, "
        "next_trading_day, trading_day_index, ym, day_of_week, holiday_name, "
        "is_source_derived) VALUES " + values +
        " ON DUPLICATE KEY UPDATE is_trading_day=VALUES(is_trading_day), "
        "trading_day_index=VALUES(trading_day_index)"
    )
    trading_added = sum(1 for r in inserts if r["is_trading_day"])
    print(f"[ok] dim_calendar 追加 {len(inserts)} 天"
          f"（交易日 {trading_added} 天，官方深交所口径，is_source_derived=0）")


def main() -> int:
    ap = argparse.ArgumentParser(description="用深交所官方日历补 dim_calendar")
    ap.add_argument("--month", action="append", help="YYYY-MM，可多次；默认当前月与下月")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    today = date.today()
    months = args.month or [f"{today:%Y-%m}", f"{today + timedelta(days=31):%Y-%m}"]

    src = SzseCalendarSource(client=HttpClient())
    new_days: list[dict] = []
    for month in sorted(set(months)):
        days = src.month_days(month)
        if not days:
            print(f"[warn] {month} 深交所返回空，跳过")
            continue
        trading = sum(1 for d in days if d["is_trading"])
        print(f"[info] {month}: {len(days)} 天，交易日 {trading} 天")
        new_days.extend(days)

    existing = load_existing()
    inserts, boundary = plan(existing, new_days)
    apply(inserts, boundary, dry_run=args.dry_run)
    if args.dry_run:
        print("[dry] 未写库")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())