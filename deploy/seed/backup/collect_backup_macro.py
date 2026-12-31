#!/usr/bin/env python3
"""P2-D2 备源宏观采集：东财 datacenter-web → 影子表 ods_macro_backup → 白名单提升。

零侵入（同 P0/P1 要求）：
- 不 import 任何 collect_mcp_* / mcp_* 模块，不改主链脚本；
- 不直接写主表 ods_macro_indicator，提升只经本脚本 --promote 的白名单步骤；
- 白名单条件：主表完全没有该 (indicator_code, period_end) 才提升，
  与主链重叠期只做交叉校验，一个字节都不动。

口径（docs/17 R7，硬性）：
- 东财只有统计期 REPORT_DATE，无发布日 → release_date 按库内
  statutory_rule 规则自行推算（月度：次月 10 日 09:30），不跨源校准；
- GDP 被排除在映射外：东财 SUM_SAME 是累计同比，主链存当季同比
  （2026-10-08 实测：H1 累计 4.7 vs 当季 4.3），不可直换，不假装能补；
- 备源行 stat_source 如实写「东方财富datacenter-web(备源)」，
  提升后主表可分辨行来源。

用法（在项目根目录）：
  python deploy/seed/backup/collect_backup_macro.py --dry-run   # 打印计划+交叉校验
  python deploy/seed/backup/collect_backup_macro.py              # 采集入影子表
  python deploy/seed/backup/collect_backup_macro.py --promote    # 采集后提升主表缺失期
"""
from __future__ import annotations

import argparse
import sys
from calendar import monthrange
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "packages"))
sys.path.insert(0, str(ROOT / "deploy" / "seed" / "realdata"))
sys.path.insert(0, str(HERE))

from core.backup_feed.eastmoney import MACRO_MAP, EastmoneyDatacenter  # noqa: E402
from core.backup_feed.http import HttpClient  # noqa: E402
from shadow_mysql import (connect, ensure_shadow_tables,  # noqa: E402
                          existing_macro_keys)
from update_orchestrator import close_batch, new_batch  # noqa: E402

SHADOW = "ods_macro_backup"
MAIN = "ods_macro_indicator"
# 交叉校验容差：CPI/PPI 同比 0.1 个百分点级；PMI 指数值同源应完全一致
XVALIDATE_TOL = 0.05


def statutory_release(period_end: date) -> datetime:
    """月度 statutory_rule（与库内 my_macro.tsv 全量实测一致）：次月 10 日 09:30。"""
    if period_end.month == 12:
        nxt = date(period_end.year + 1, 1, 10)
    else:
        nxt = date(period_end.year, period_end.month + 1, 10)
    return datetime(nxt.year, nxt.month, nxt.day, 9, 30)


def fetch_and_shadow(conn, *, n_periods: int, dry_run: bool) -> tuple[list[dict], list[dict]]:
    """返回 (影子新行, 重叠期校验差异)。"""
    dc = EastmoneyDatacenter(client=HttpClient())
    rows = dc.fetch_macro_periods(n_periods=n_periods)
    if not rows:
        raise RuntimeError("东财宏观返回 0 行，源可能改版，拒绝继续")

    # 与主表重叠期交叉校验（不是缺口也校验——这正是备源的价值之一）
    keys = [(r["indicator_code"], r["period_end"].isoformat()) for r in rows]
    main_values: dict[tuple[str, str], float] = {}
    clauses = " OR ".join(["(indicator_code=%s AND period_end=%s)"] * len(keys))
    params: list[str] = []
    for code, period in keys:
        params.extend([code, period])
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT indicator_code, DATE_FORMAT(period_end,'%%Y-%%m-%%d'), value "
            f"FROM {MAIN} WHERE {clauses}", tuple(params))
        for code, period, value in cur.fetchall():
            main_values[(code, period)] = float(value)

    diffs: list[dict] = []
    for r in rows:
        k = (r["indicator_code"], r["period_end"].isoformat())
        if k in main_values:
            delta = abs(main_values[k] - r["value"])
            status = "OK" if delta <= XVALIDATE_TOL else "MISMATCH"
            diffs.append({**r, "main_value": main_values[k], "delta": delta,
                          "status": status})

    if dry_run:
        for r in rows:
            rel = statutory_release(r["period_end"])
            print(f"[dry] {r['indicator_code']} {r['period_end']} "
                  f"value={r['value']} release={rel:%Y-%m-%d %H:%M} "
                  f"({r['report_time']})")
        print(f"[dry] 重叠期交叉校验 {len(diffs)} 条：")
        for d in diffs:
            print(f"[dry]   {d['status']}: {d['indicator_code']} "
                  f"{d['period_end']} 备源={d['value']} 主链={d['main_value']} "
                  f"差={d['delta']:.4f}")
        return [], diffs

    ensure_shadow_tables(conn)
    with conn.cursor() as cur:
        for r in rows:
            rel = statutory_release(r["period_end"])
            cur.execute(
                f"INSERT INTO {SHADOW} (indicator_code, indicator_name, frequency, "
                "unit, period_end, release_date, release_date_source, value, "
                "yoy, mom, available_at, stat_source, data_class) "
                "VALUES (%s,%s,'M',%s,%s,%s,'statutory_rule',%s,NULL,NULL,%s,%s,'PUBLIC') "
                "ON DUPLICATE KEY UPDATE value=VALUES(value), stat_source=VALUES(stat_source)",
                (r["indicator_code"], r["indicator_name"], r["unit"],
                 r["period_end"], rel.date(), r["value"], rel,
                 r["stat_source"]),
            )
    conn.commit()
    return rows, diffs


def promote(conn, diffs: list[dict]) -> int:
    """白名单提升：只提升主表没有的 (indicator_code, period_end)。

    重叠期 MISMATCH 的行即使主表缺失也不提（本方案里它们不会同时发生
    ——MISMATCH 定义就是主表有值 ——但条件分开写，语义自守）。
    """
    mismatch_keys = {(d["indicator_code"], d["period_end"].isoformat())
                     for d in diffs if d["status"] == "MISMATCH"}
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT indicator_code, DATE_FORMAT(period_end,'%Y-%m-%d') FROM {SHADOW}"
        )
        shadow_keys = [(c, p) for c, p in cur.fetchall()]
    missing = [k for k in shadow_keys
               if k not in mismatch_keys
               and not existing_macro_keys(conn, MAIN, [k])]
    if not missing:
        print("[ok] 主表无缺失期，无需提升（备源当前仅提供能力与交叉校验）")
        return 0
    clauses = " OR ".join(["(indicator_code=%s AND period_end=%s)"] * len(missing))
    params: list[str] = []
    for code, period in missing:
        params.extend([code, period])
    with conn.cursor() as cur:
        cur.execute(
            f"INSERT INTO {MAIN} (indicator_code, indicator_name, frequency, unit, "
            "period_end, release_date, release_date_source, value, yoy, mom, "
            "available_at, stat_source, data_class) "
            f"SELECT s.indicator_code, s.indicator_name, s.frequency, s.unit, "
            "s.period_end, s.release_date, s.release_date_source, s.value, s.yoy, "
            "s.mom, s.available_at, s.stat_source, s.data_class "
            f"FROM {SHADOW} s WHERE {clauses}", tuple(params))
        cur.execute(f"SELECT COUNT(*) FROM {MAIN}")
        total_after = cur.fetchone()[0]
    conn.commit()
    print(f"[ok] 提升缺失期 {len(missing)} 条，主表总量 {total_after}")
    return len(missing)


def main() -> int:
    ap = argparse.ArgumentParser(description="备源宏观采集（东财→影子表→白名单提升）")
    ap.add_argument("--periods", type=int, default=6, help="每个指标取最近 N 期")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--promote", action="store_true", help="采集后提升主表缺失期")
    args = ap.parse_args()

    conn = connect()
    try:
        rows, diffs = fetch_and_shadow(conn, n_periods=args.periods,
                                      dry_run=args.dry_run)
        mismatch = [d for d in diffs if d["status"] == "MISMATCH"]
        for d in mismatch:
            print(f"[gate] 交叉校验不一致：{d['indicator_code']} {d['period_end']} "
                  f"备源={d['value']} 主链={d['main_value']}（保留主链值，不覆盖）")
        ok = [d for d in diffs if d["status"] == "OK"]
        if ok:
            print(f"[ok] 重叠期 {len(ok)} 条与主链一致（容差 {XVALIDATE_TOL}）")

        if args.dry_run:
            return 0

        bid = new_batch("INCREMENTAL", "backup-runner", "manual")
        n_promoted = promote(conn, diffs) if args.promote else 0
        close_batch(
            bid, "SUCCEEDED",
            rows_in=len(rows), rows_written=len(rows), rows_rejected=len(mismatch),
            message=(f"backup链路宏观：东财 {len(MACRO_MAP)} 指标入影子表 {len(rows)} 行，"
                     f"重叠校验 OK {len(ok)} / MISMATCH {len(mismatch)}，"
                     f"白名单提升 {n_promoted} 条（GDP 因累计口径排除）"),
        )
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())