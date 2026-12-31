#!/usr/bin/env python3
"""影子表 → 主表的显式提升（docs/17 §4.2，严格白名单）。

提升条件（两条同时满足，缺一不可）：
1. 主表 ods.market_bar 完全没有该 (symbol, trade_date) —— MCP 已有的行一个字节都不动；
2. 影子行 quality_flags = 0 —— 质量闸未通过的不提升，只留档影子表。

容量：禁止把整表 main 的 (symbol, trade_date) 拉进 JOIN 右表（FillingRightJoinSide
易 Code 241）。右表只取「影子候选键」交集。

用法（在项目根目录）：
  python deploy/seed/backup/promote_backup.py --dry-run   # 只打印将提升的行数
  python deploy/seed/backup/promote_backup.py --yes       # 执行提升
  python deploy/seed/backup/promote_backup.py --yes --refresh-dwd  # 提升后刷新明细层
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "packages"))
sys.path.insert(0, str(ROOT / "deploy" / "seed" / "realdata"))

from update_orchestrator import ch  # noqa: E402

MAIN = "ods.market_bar"
SHADOW = "ods.market_bar_backup"
_QSET = "SETTINGS max_memory_usage = 250000000, max_threads = 1"


def table_columns(table: str) -> list[str]:
    raw = ch(f"DESCRIBE TABLE {table}")
    return [line.split("\t", 1)[0].strip()
            for line in raw.splitlines() if line.split("\t", 1)[0].strip()]


def _candidate_keys_sql() -> str:
    """影子表中 quality_flags=0 的主键集合（通常远小于主表）。"""
    return (
        f"SELECT symbol, trade_date FROM {SHADOW} "
        "WHERE quality_flags = 0 "
        "GROUP BY symbol, trade_date"
    )


def _eligible_count_sql() -> str:
    """左表=影子候选；右表=主表中与候选键交集。ANTI JOIN 避免整表 hash。"""
    keys = _candidate_keys_sql()
    return (
        "SELECT count() FROM ("
        f"{keys}"
        ") AS s "
        "LEFT ANTI JOIN ("
        f"SELECT symbol, trade_date FROM {MAIN} "
        f"WHERE (symbol, trade_date) IN ({keys})"
        ") AS m USING (symbol, trade_date) "
        f"{_QSET}"
    )


def _promote_insert_sql(cols: list[str]) -> str:
    col_list = ",".join(cols)
    select_list = ",".join(f"s.{c}" for c in cols)
    keys = _candidate_keys_sql()
    # 按行取影子最新版本（避免 FINAL 全表），再 anti-join 主表已有键
    return (
        f"INSERT INTO {MAIN} ({col_list}) "
        f"SELECT {select_list} FROM ("
        "SELECT "
        + ",".join(
            ("symbol" if c == "symbol" else
             "trade_date" if c == "trade_date" else
             # argMax 实参同样要表全限定：AS {c} 的输出别名会把裸列名
             # 解析成别名自身（c=ingested_at 时报聚合套聚合 Code 184）。
             f"argMax({SHADOW}.{c}, {SHADOW}.ingested_at) AS {c}")
            for c in cols
        )
        # WHERE 里 quality_flags 必须表全限定：裸写会被 ClickHouse 解析成
        # 同层 SELECT 的 argMax(...) AS quality_flags 别名 → Code 184
        # ILLEGAL_AGGREGATION（2026-12-21 实测：候选非零时必炸，零候选静默跳过）。
        + f" FROM {SHADOW} WHERE {SHADOW}.quality_flags = 0 "
        "GROUP BY symbol, trade_date"
        ") AS s "
        "LEFT ANTI JOIN ("
        f"SELECT symbol, trade_date FROM {MAIN} "
        f"WHERE (symbol, trade_date) IN ({keys})"
        ") AS m USING (symbol, trade_date) "
        f"{_QSET}"
    )


def promote(*, dry_run: bool) -> int:
    shadow_cols = table_columns(SHADOW)
    main_cols = table_columns(MAIN)
    cols = [c for c in main_cols if c in shadow_cols]  # 主表列序为准
    missing = [c for c in ("symbol", "trade_date", "close", "is_real", "asset_type")
               if c not in cols]
    if missing:
        raise RuntimeError(f"影子表与主表缺公共列: {missing}")
    if "ingested_at" not in shadow_cols:
        raise RuntimeError("影子表缺 ingested_at，无法按版本去重")

    eligible = int(ch(_eligible_count_sql()) or "0")
    flagged = int(ch(
        f"SELECT count() FROM {SHADOW} WHERE quality_flags != 0 {_QSET}"
    ) or "0")
    shadow_total = int(ch(f"SELECT count() FROM {SHADOW} {_QSET}") or "0")
    if dry_run:
        print(f"[dry] 符合提升条件 {eligible} 行"
              f"（影子表共 {shadow_total} 行，质量标记 {flagged} 行）")
        return 0
    if not eligible:
        print("[ok] 没有可提升的行")
        return 0

    ch(_promote_insert_sql(cols))
    promoted = int(ch(
        "SELECT count() FROM ("
        f"SELECT symbol, trade_date FROM {MAIN} "
        "WHERE source IN ('BACKUP_TENCENT','BACKUP_SINA') "
        "GROUP BY symbol, trade_date"
        f") {_QSET}"
    ) or "0")
    print(f"[ok] 提升完成，本次候选 {eligible} 行；"
          f"主表中 source=BACKUP_* 去重后共 {promoted} 行")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="影子表提升主表（白名单补缺）")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--yes", action="store_true", help="确认执行（默认只读不写）")
    ap.add_argument("--refresh-dwd", action="store_true",
                    help="提升后刷新 dwd.bar_daily 明细层（默认关闭）")
    args = ap.parse_args(argv)
    if not args.dry_run and not args.yes:
        print("[refuse] 需 --yes 才写主表；先 --dry-run 查看数量")
        return 2
    rc = promote(dry_run=args.dry_run)
    if rc == 0 and args.yes and args.refresh_dwd:
        import subprocess
        subprocess.run([sys.executable,
                         str(ROOT / "deploy" / "seed" / "realdata" / "refresh_dwd.py")],
                        check=True)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
