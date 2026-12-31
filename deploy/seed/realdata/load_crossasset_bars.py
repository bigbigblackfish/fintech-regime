#!/usr/bin/env python3
"""把已校验的跨资产 CSV 写入 ClickHouse ods.market_bar。

只追加标的代码以 JY: 开头的债券、商品、汇率行。
不按月 DROP PARTITION，也不做全表 DELETE，避免重写股票分区。
同一主键重跑由 ReplacingMergeTree 去重，读取使用 FINAL。
校验未通过时不写库。
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[2] / "packages"))

from collect_mcp_crossasset import verify  # noqa: E402
from core.adapters import bar_ods_row, crossasset_row_to_bar  # noqa: E402
from update_orchestrator import ch, mysql  # noqa: E402

CSV_PATH = HERE / "raw" / "crossasset" / "crossasset_daily.csv"

INSERT_COLUMNS = [
    "symbol", "trade_date", "open", "high", "low", "close", "volume",
    "amount", "turnover_rate", "adj_factor", "available_at", "source",
    "data_class", "quality_flags", "is_real", "asset_type", "adj_mode",
    "lineage_key",
]


def _table_columns() -> set[str]:
    raw = ch("DESCRIBE TABLE ods.market_bar")
    cols = set()
    for line in raw.splitlines():
        name = line.split("\t", 1)[0].strip()
        if name:
            cols.add(name)
    return cols


def _rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _tsv(rows: list[dict], columns: list[str]) -> str:
    lines = ["\t".join(columns)]
    for raw in rows:
        try:
            bar = crossasset_row_to_bar(raw)
        except ValueError as exc:
            raise RuntimeError(str(exc)) from exc
        code = str(raw["indicator_code"]).strip()
        record = bar_ods_row(bar, lineage_key=f"mcp:jy/macro:{code}")
        lines.append("\t".join(str(record[c]) for c in columns))
    return "\n".join(lines) + "\n"


def load(path: Path = CSV_PATH) -> int:
    if verify(path, strict=False) != 0:
        print("[FAIL] 校验未通过，不写入 ClickHouse")
        return 2
    rows = _rows(path)
    # 不按标的 DELETE：market_bar 按月分区，删除会重写含股票的全部分区，
    # 低内存 ClickHouse 会触发 MEMORY_LIMIT。新标的直接插入；
    # 同一 (symbol, trade_date) 重跑靠 ReplacingMergeTree；去重读走 dwd / GROUP BY，禁全表 FINAL。
    present = _table_columns()
    columns = [c for c in INSERT_COLUMNS if c in present]
    missing = [c for c in ("symbol", "trade_date", "close", "asset_type", "is_real") if c not in columns]
    if missing:
        raise RuntimeError(f"ods.market_bar 缺少列: {missing}")
    ch("INSERT INTO ods.market_bar FORMAT TSVWithNames\n" + _tsv(rows, columns))
    n = ch(
        "SELECT count() FROM ("
        "SELECT symbol, trade_date FROM ods.market_bar "
        "WHERE is_real=1 AND asset_type IN ('BOND','COMMODITY','FX') "
        "GROUP BY symbol, trade_date"
        ") SETTINGS max_memory_usage = 250000000, max_threads = 1"
    )
    print(f"[ok] 跨资产去重行数 {n}")
    # 2026-12-31 起改为缺口增量：按水位后的新行推受影响月份做分区级重灌
    # （refresh_dwd --months-from），不再触发全窗整表重建——重启后多管道
    # 并发补跑时全窗重建曾把进程总内存顶穿（Code 241, total）。
    # 注意：采集 CSV 每轮都是全窗（2023-10 起），按 CSV 全量推月份会退化成
    # 39 个月重建，故以水位为界；水位读不到时回退 CSV 全量（首跑等场景）。
    # 老月份的源端更正行罕见，全窗重建留给备链提升/模型定版手动执行。
    try:
        watermark = (mysql(
            "SELECT last_period_end FROM ingestion_watermark "
            "WHERE dataset='ods.market_bar' AND target='BOND;COMMODITY;FX'",
            True,
        ) or "").strip()
    except Exception:  # noqa: BLE001 — 水位读不到时按 CSV 全量月份兜底
        watermark = ""
    fresh = [
        r for r in rows
        if not watermark or str(r.get("trade_date") or "")[:10] > watermark
    ]
    months = sorted({
        int(str(r.get("trade_date") or "")[:7].replace("-", ""))
        for r in fresh
        if str(r.get("trade_date") or "").strip()
    })
    if not months:
        print(f"[ok] 水位 {watermark or 'N/A'} 后无新行，跳过 dwd 刷新")
        return 0
    print(f"[load] 增量刷新 dwd 月份 {months}", flush=True)
    from refresh_dwd import main as refresh_dwd

    return refresh_dwd(["--months-from", str(min(months))])


if __name__ == "__main__":
    raise SystemExit(load())
