#!/usr/bin/env python3
"""从贴源表刷新物理明细层。

先写入旁路表，行数与贴源去重主键一致后再交换。
贴源表不删、不改分区。

容量约束（16GB 机 / CH 进程硬顶约 1GB）：
  - 禁止对全表或大月分区使用 ``ods.market_bar FINAL``（ReplacingMergeTree
    的 FINAL 在 700 万+ 行上会把总内存顶过 953MiB）；
  - 按 ``toYYYYMM(trade_date)`` 分片，用 ``GROUP BY (symbol, trade_date)
    + argMax(..., ingested_at)`` 取最新版本；
  - 单查询 ``max_memory_usage=250MB``、``max_threads=1``；
  - 明细交换后按月写入 ``dws.bar_symbol_span``，页面只读这张汇总。

``python refresh_dwd.py --span-only`` 只重建汇总，不重刷明细。
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "packages"))

from update_orchestrator import ch  # noqa: E402
from core.bar_span import (  # noqa: E402
    NEXT_TABLE,
    SPAN_TABLE,
    STAGE_DDL,
    STAGE_TABLE,
    month_insert_sql,
    months_fallback_sql,
    parts_months_sql,
    rollup_insert_sql,
)

DDL = ROOT / "deploy" / "clickhouse" / "09_dwd.sql"
SPAN_DDL = ROOT / "deploy" / "clickhouse" / "16_bar_symbol_span.sql"
_QSET = "SETTINGS max_memory_usage = 250000000, max_threads = 1"


def _int(sql: str) -> int:
    text = ch(sql).strip()
    if not text:
        return 0
    return int(text.split()[0])


def _apply_sql_file(path: Path) -> None:
    kept = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("--"):
            continue
        kept.append(line)
    for stmt in "\n".join(kept).split(";"):
        sql = stmt.strip()
        if sql:
            ch(sql)


def _apply_ddl() -> None:
    _apply_sql_file(DDL)


def _drop_caches() -> None:
    """降低 mark/解压缓存占用，给分片 INSERT 腾出进程内存。失败忽略。"""
    for stmt in (
        "SYSTEM DROP MARK CACHE",
        "SYSTEM DROP UNCOMPRESSED CACHE",
    ):
        try:
            ch(stmt)
        except Exception as exc:  # noqa: BLE001
            print(f"[refresh_dwd] cache-drop skip: {exc}", flush=True)


def _bar_dedup_select(month: int) -> str:
    """不带 FINAL：按主键取 ingested_at 最新一行。"""
    return (
        "SELECT symbol, trade_date, "
        "tupleElement(t, 1) AS asset_type, "
        "tupleElement(t, 2) AS open, "
        "tupleElement(t, 3) AS high, "
        "tupleElement(t, 4) AS low, "
        "tupleElement(t, 5) AS close, "
        "tupleElement(t, 6) AS volume, "
        "tupleElement(t, 7) AS amount, "
        "tupleElement(t, 8) AS available_at, "
        "tupleElement(t, 9) AS source, "
        "tupleElement(t, 10) AS data_class, "
        "tupleElement(t, 11) AS quality_flags, "
        "tupleElement(t, 12) AS lineage_key, "
        "tupleElement(t, 13) AS is_real, "
        "multiIf(tupleElement(t, 1) = 'BOND', 'YIELD', "
        "tupleElement(t, 1) IN ('COMMODITY', 'FX'), 'LEVEL', 'PRICE') AS value_kind "
        "FROM ("
        "SELECT symbol, trade_date, "
        "argMax(tuple(asset_type, open, high, low, close, volume, amount, "
        "available_at, source, data_class, quality_flags, lineage_key, is_real), "
        "ingested_at) AS t "
        "FROM ods.market_bar "
        f"WHERE is_real = 1 AND toYYYYMM(trade_date) = {int(month)} "
        "GROUP BY symbol, trade_date"
        ")"
    )


def refresh_bars() -> tuple[int, int]:
    months = [
        line.strip()
        for line in ch(
            "SELECT DISTINCT toYYYYMM(trade_date) FROM ods.market_bar "
            f"WHERE is_real = 1 ORDER BY 1 {_QSET}"
        ).splitlines()
        if line.strip()
    ]
    _drop_caches()
    ch("DROP TABLE IF EXISTS dwd.bar_daily_next")
    ch("CREATE TABLE dwd.bar_daily_next AS dwd.bar_daily")
    for month in months:
        if not month.isdigit():
            raise RuntimeError(f"无法识别的月份分区: {month}")
        print(f"[refresh_dwd] bars month={month}", flush=True)
        ch(
            "INSERT INTO dwd.bar_daily_next "
            f"{_bar_dedup_select(int(month))} {_QSET}"
        )
    rows = _int(f"SELECT count() FROM dwd.bar_daily_next {_QSET}")
    keys = 0
    ods = 0
    for month in months:
        m = int(month)
        keys += _int(
            "SELECT count() FROM ("
            "SELECT symbol, trade_date FROM dwd.bar_daily_next "
            f"WHERE toYYYYMM(trade_date) = {m} GROUP BY symbol, trade_date"
            f") {_QSET}"
        )
        ods += _int(
            "SELECT count() FROM ("
            "SELECT symbol, trade_date FROM ods.market_bar "
            f"WHERE is_real = 1 AND toYYYYMM(trade_date) = {m} "
            "GROUP BY symbol, trade_date"
            f") {_QSET}"
        )
    if rows != keys or rows != ods:
        ch("DROP TABLE IF EXISTS dwd.bar_daily_next")
        raise RuntimeError(f"明细行数不一致 rows={rows} keys={keys} ods={ods}")
    ch("EXCHANGE TABLES dwd.bar_daily AND dwd.bar_daily_next")
    ch("DROP TABLE IF EXISTS dwd.bar_daily_next")
    return rows, ods


def _parse_months(text: str) -> list[int]:
    months: list[int] = []
    for line in text.splitlines():
        part = line.strip()
        if part.isdigit() and len(part) == 6:
            months.append(int(part))
    return months


def _span_months() -> list[int]:
    try:
        return _parse_months(ch(parts_months_sql()))
    except Exception as exc:  # noqa: BLE001
        print(f"[refresh_dwd] system.parts 不可用，改为按月扫描: {exc}", flush=True)
        return _parse_months(ch(months_fallback_sql()))


def _active_bar_rows() -> int:
    """MergeTree 行数走 part 元数据，不扫明细。"""
    return _int(
        "SELECT ifNull(sum(rows), 0) FROM system.parts "
        "WHERE database = 'dwd' AND table = 'bar_daily' AND active"
    )


def refresh_bar_span() -> int:
    """按月把明细收成标的级汇总，成功后才交换。失败保留上一版。"""
    _apply_sql_file(SPAN_DDL)
    _drop_caches()
    months = _span_months()
    if not months and _active_bar_rows() > 0:
        raise RuntimeError("dwd.bar_daily 有数据但读不到月份分区，未覆盖已有汇总")
    ch(f"DROP TABLE IF EXISTS {STAGE_TABLE}")
    ch(STAGE_DDL)
    ch(f"DROP TABLE IF EXISTS {NEXT_TABLE}")
    ch(f"CREATE TABLE {NEXT_TABLE} AS {SPAN_TABLE}")
    rows = 0
    try:
        for month in months:
            print(f"[refresh_dwd] span month={month}", flush=True)
            ch(month_insert_sql(month))
        ch(rollup_insert_sql())
        rows = _int(f"SELECT count() FROM {NEXT_TABLE} {_QSET}")
        if months and rows <= 0:
            raise RuntimeError(f"行情汇总为空 months={len(months)}")
        ch(f"EXCHANGE TABLES {SPAN_TABLE} AND {NEXT_TABLE}")
    finally:
        ch(f"DROP TABLE IF EXISTS {NEXT_TABLE}")
        ch(f"DROP TABLE IF EXISTS {STAGE_TABLE}")
    return rows


def refresh_macro() -> tuple[int, int]:
    ch("DROP TABLE IF EXISTS dwd.macro_indicator_next")
    ch("CREATE TABLE dwd.macro_indicator_next AS dwd.macro_indicator")
    # 宏观行数很小；仍避免 FINAL，与行情口径一致。
    ch(
        "INSERT INTO dwd.macro_indicator_next "
        "SELECT indicator_code, "
        "argMax(indicator_name, ingested_at), "
        "argMax(frequency, ingested_at), "
        "argMax(unit, ingested_at), "
        "period_end, "
        "argMax(release_date, ingested_at), "
        "argMax(release_date_source, ingested_at), "
        "argMax(value, ingested_at), "
        "argMax(available_at, ingested_at), "
        "argMax(stat_source, ingested_at), "
        "argMax(ifNull(data_class, 'PUBLIC'), ingested_at) "
        "FROM ods.macro_indicator "
        "GROUP BY indicator_code, period_end "
        f"{_QSET}"
    )
    rows = _int(f"SELECT count() FROM dwd.macro_indicator_next {_QSET}")
    ods = _int(
        "SELECT count() FROM ("
        "SELECT indicator_code, period_end FROM ods.macro_indicator "
        "GROUP BY indicator_code, period_end"
        f") {_QSET}"
    )
    keys = _int(
        "SELECT count() FROM ("
        "SELECT indicator_code, period_end FROM dwd.macro_indicator_next "
        "GROUP BY indicator_code, period_end"
        f") {_QSET}"
    )
    if rows != keys or rows != ods:
        ch("DROP TABLE IF EXISTS dwd.macro_indicator_next")
        raise RuntimeError(f"宏观明细行数不一致 rows={rows} keys={keys} ods={ods}")
    ch("EXCHANGE TABLES dwd.macro_indicator AND dwd.macro_indicator_next")
    ch("DROP TABLE IF EXISTS dwd.macro_indicator_next")
    return rows, ods


def refresh_bars_incremental(months: list[int]) -> tuple[int, int]:
    """只 DROP+重灌指定月份分区（AGENTS §3「按分区清空再写」），老分区不动。

    背景：跨资产等小批日更此前每次触发 202406 起全窗整表重建
    （31 个月 × 3 条查询 + DROP/CREATE/EXCHANGE）；重启后多管道并发
    补跑时叠加后台 merge，把进程总内存顶穿 1.46 GiB（2026-12-31
    Code 241, total limit）。月级增量把常规日更的重活收敛到受影响月份，
    全窗重建留给备链提升/模型定版等需要整体对账的场合手动执行。
    每月核对 dwd 与 ods 去重主键一致才继续，失败抛错不换表。
    """
    ch("DROP TABLE IF EXISTS dwd.bar_daily_next")
    rows = 0
    ods_total = 0
    for month in months:
        if not 190001 <= int(month) <= 999912:
            raise RuntimeError(f"无法识别的月份分区: {month}")
        print(f"[refresh_dwd] bars month={month} (incremental)", flush=True)
        ch(f"ALTER TABLE dwd.bar_daily DROP PARTITION {int(month)}")
        ch(f"INSERT INTO dwd.bar_daily {_bar_dedup_select(int(month))} {_QSET}")
        keys = _int(
            "SELECT count() FROM ("
            "SELECT symbol, trade_date FROM dwd.bar_daily "
            f"WHERE toYYYYMM(trade_date) = {int(month)} GROUP BY symbol, trade_date"
            f") {_QSET}"
        )
        src = _int(
            "SELECT count() FROM ("
            "SELECT symbol, trade_date FROM ods.market_bar "
            f"WHERE is_real = 1 AND toYYYYMM(trade_date) = {int(month)} "
            "GROUP BY symbol, trade_date"
            f") {_QSET}"
        )
        if keys != src:
            raise RuntimeError(f"月份 {month} 去重主键不一致 dwd={keys} ods={src}")
        rows += keys
        ods_total += src
    return rows, ods_total


def _argv_months(argv: list[str]) -> list[int] | None:
    """--months-from YYYYMM：刷新 >= 该月的全部分区（缺口增量）。"""
    if "--months-from" not in argv:
        return None
    i = argv.index("--months-from")
    if i + 1 >= len(argv) or not argv[i + 1].isdigit():
        raise RuntimeError("用法: refresh_dwd.py --months-from YYYYMM")
    lo = int(argv[i + 1])
    months = [
        int(line.strip())
        for line in ch(
            "SELECT DISTINCT toYYYYMM(trade_date) FROM ods.market_bar "
            f"WHERE is_real = 1 AND toYYYYMM(trade_date) >= {lo} "
            f"ORDER BY 1 {_QSET}"
        ).splitlines()
        if line.strip().isdigit()
    ]
    return months


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else list(argv)
    span_only = "--span-only" in args
    if span_only:
        rows = refresh_bar_span()
        print(f"[ok] dws.bar_symbol_span {rows} 行")
        return 0
    _apply_ddl()
    months = _argv_months(args)
    if months is not None:
        bars, ods_bars = refresh_bars_incremental(months)
    else:
        bars, ods_bars = refresh_bars()
    span_error: Exception | None = None
    try:
        span_rows = refresh_bar_span()
        print(f"[ok] dws.bar_symbol_span {span_rows} 行")
    except Exception as exc:  # noqa: BLE001
        span_error = exc
        print(
            "[refresh_dwd] 行情汇总失败（明细已交换，可再执行 --span-only）: "
            f"{exc}",
            flush=True,
        )
    macro, ods_macro = refresh_macro()
    print(f"[ok] dwd.bar_daily {bars} 行，与贴源去重主键 {ods_bars} 一致")
    print(f"[ok] dwd.macro_indicator {macro} 行，与贴源去重 {ods_macro} 一致")
    if span_error:
        raise span_error
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
