#!/usr/bin/env python3
"""把误用 .SH 的中证指数代码迁到 .CSI，并与 index_meta_loader 对齐。

入口：
  docker exec ingestion-worker python deploy/seed/realdata/migrate_index_csi_suffix.py
  docker exec ingestion-worker python deploy/seed/realdata/migrate_index_csi_suffix.py --dry-run

映射表见 index_meta_loader.INDEX_SYMBOL_MIGRATIONS。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[2] / "packages"))

from index_meta_loader import INDEX_SYMBOL_MIGRATIONS  # noqa: E402
from update_orchestrator import ch  # noqa: E402


TABLES = (
    "ods.market_bar",
    "dwd.bar_daily",
    "ods.market_bar_backup",
)


def _count(symbol: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for table in TABLES:
        try:
            text = ch(
                f"SELECT count() FROM {table} WHERE symbol = '{symbol}' "
                "SETTINGS max_memory_usage = 200000000, max_threads = 1"
            ).strip()
            out[table] = int(text or 0)
        except Exception as exc:  # noqa: BLE001
            out[table] = -1
            print(f"count-fail {table} {symbol}: {exc}", flush=True)
    return out


def migrate_one(old: str, new: str, *, dry_run: bool) -> None:
    before_old = _count(old)
    before_new = _count(new)
    print(f"{old} → {new} before_old={before_old} before_new={before_new}", flush=True)
    if dry_run:
        return
    for table in TABLES:
        n = before_old.get(table, 0)
        if n <= 0:
            continue
        # symbol 是排序键，不能 UPDATE；改为插入新代码再删旧行。
        ch(
            f"INSERT INTO {table} SELECT * REPLACE('{new}' AS symbol) "
            f"FROM {table} WHERE symbol = '{old}'"
        )
        ch(
            f"ALTER TABLE {table} DELETE WHERE symbol = '{old}' "
            "SETTINGS mutations_sync = 1"
        )
        print(f"  copied+deleted {table} rows~{n}", flush=True)
    after_old = _count(old)
    after_new = _count(new)
    print(f"  after_old={after_old} after_new={after_new}", flush=True)


def patch_stage_files() -> None:
    """同步改 stage/instrument 里的展示代码（若存在）。"""
    stage = HERE / "stage" / "my_instrument.tsv"
    if not stage.is_file():
        return
    text = stage.read_text(encoding="utf-8-sig")
    orig = text
    for old, new in INDEX_SYMBOL_MIGRATIONS.items():
        text = text.replace(old, new)
    if text != orig:
        stage.write_text(text, encoding="utf-8")
        print(f"patched {stage.name}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="中证指数 .SH → .CSI 存量迁移")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if not INDEX_SYMBOL_MIGRATIONS:
        print("无迁移映射", flush=True)
        return 0
    for old, new in INDEX_SYMBOL_MIGRATIONS.items():
        migrate_one(old, new, dry_run=args.dry_run)
    if not args.dry_run:
        patch_stage_files()
    print("done", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
