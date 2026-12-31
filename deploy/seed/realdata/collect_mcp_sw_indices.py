#!/usr/bin/env python3
"""拉取申万一级、二级行业指数名单与日频行情。

名单：gangtise block_constituents 按板块 ID 取全量（801xxx.SWI）。
行情：gangtise quote，adjust_mode=none，分批落盘到 raw/quotes/。

用法
----
    python collect_mcp_sw_indices.py --discover
    python collect_mcp_sw_indices.py --fetch --end 2026-09-30
    python collect_mcp_sw_indices.py --discover --fetch
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
RAW = HERE / "raw"
QUOTE_DIR = RAW / "quotes"
CATALOG = RAW / "index_catalog.json"

if str(ROOT / "packages") not in sys.path:
    sys.path.insert(0, str(ROOT / "packages"))
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from core.universe_batches import (  # noqa: E402
    HISTORY_START,
    QuoteBatch,
    build_coverage_plan,
    plan_quote_batches,
    union_symbols,
)
from index_meta_loader import BENCHMARK_INDEX_META  # noqa: E402

import collect_mcp_universe as quote_util  # noqa: E402

TOOL_BLOCK = "mcp__http-service-gangtise__block_constituents"
TOOL_QUOTE = "mcp__http-service-gangtise__quote"
SWI_RE = re.compile(r"\b(\d{6})\.SWI\b", re.I)

# gangtise 板块 ID（keyword 搜「申万一级行业」「申万二级」可得）
SW_TIERS = (
    ("sw_l1", "2000000014", "申万一级行业"),
    ("sw_l2", "2000000015", "申万二级"),
)


def _call(tool_id: str, arguments: dict):
    from mcp_runtime import call_tool

    return call_tool(tool_id, arguments)


def _parse_constituent_rows(raw) -> list[dict[str, str]]:
    url = quote_util.find_download_url(raw)
    text = quote_util._download_text(url) if url else (
        raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
    )
    rows: list[dict[str, str]] = []
    reader = csv.DictReader(text.splitlines())
    if not reader.fieldnames:
        return rows
    code_key = next((k for k in reader.fieldnames if "security_code" in k.lower()), "security_code")
    name_key = next((k for k in reader.fieldnames if "security_name" in k.lower()), "security_name")
    for row in reader:
        sym = (row.get(code_key) or "").strip().upper()
        if not re.fullmatch(r"\d{6}\.SWI", sym, re.I):
            m = SWI_RE.search(sym)
            if not m:
                continue
            sym = f"{m.group(1).upper()}.SWI"
        name = (row.get(name_key) or sym).strip()
        code = sym.split(".")[0]
        rows.append({"symbol": sym, "name": name, "industry_code": code})
    return rows


def discover() -> dict:
    catalog: dict = {
        "updated_at": date.today().isoformat(),
        "benchmark": [{"symbol": k, "name": v} for k, v in BENCHMARK_INDEX_META.items()],
        "sw_l1": [],
        "sw_l2": [],
    }
    for tier, sector_id, label in SW_TIERS:
        raw = _call(TOOL_BLOCK, {"sector_id": sector_id})
        items = _parse_constituent_rows(raw)
        if tier == "sw_l1" and len(items) < 25:
            raise RuntimeError(f"{label} 仅 {len(items)} 条，疑似未取全")
        if tier == "sw_l2" and len(items) < 100:
            raise RuntimeError(f"{label} 仅 {len(items)} 条，疑似未取全")
        for item in items:
            item["tier"] = tier
        catalog[tier] = items
        time.sleep(0.5)
    l1_prefix: dict[str, str] = {}
    for row in catalog.get("sw_l1") or []:
        code = str(row.get("industry_code") or "")[:4]
        label = str(row.get("name") or "").removeprefix("申万").strip()
        if code:
            l1_prefix[code] = label
    for row in catalog.get("sw_l2") or []:
        code = str(row.get("industry_code") or "")
        row["parent_l1_name"] = l1_prefix.get(code[:4], "")
    RAW.mkdir(parents=True, exist_ok=True)
    CATALOG.write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8")
    return catalog


def sw_symbols(catalog: dict) -> list[str]:
    out: list[str] = []
    for tier in ("sw_l1", "sw_l2"):
        for row in catalog.get(tier) or []:
            out.append(str(row["symbol"]).upper())
    return union_symbols(out)


def batch_path(batch: QuoteBatch) -> Path:
    token = f"{batch.symbols[0]}_{batch.symbols[-1]}_{len(batch.symbols)}"
    return QUOTE_DIR / (
        f"univ_{batch.pool.lower()}_{token}_{batch.start:%Y%m%d}_{batch.end:%Y%m%d}.csv"
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="申万行业指数目录与日频行情")
    ap.add_argument("--discover", action="store_true", help="拉取申万一/二级指数名单写 index_catalog.json")
    ap.add_argument("--fetch", action="store_true", help="按目录分批拉日 K")
    ap.add_argument("--end", default=date.today().isoformat())
    ap.add_argument("--history-start", default=HISTORY_START.isoformat())
    ap.add_argument("--incremental-start", default="")
    ap.add_argument("--no-resume", action="store_true")
    args = ap.parse_args()
    if not args.discover and not args.fetch:
        args.discover = True

    catalog = json.loads(CATALOG.read_text(encoding="utf-8")) if CATALOG.is_file() else {}
    if args.discover:
        catalog = discover()
        print(json.dumps({
            "sw_l1": len(catalog.get("sw_l1") or []),
            "sw_l2": len(catalog.get("sw_l2") or []),
        }, ensure_ascii=False))

    if not args.fetch:
        return 0

    if not catalog:
        raise SystemExit("缺少 index_catalog.json，请先 --discover")

    history_start = date.fromisoformat(args.history_start)
    history_end = date.fromisoformat(args.end)
    incremental = date.fromisoformat(args.incremental_start) if args.incremental_start else None
    indices = sw_symbols(catalog)
    covered = quote_util.symbols_on_disk(QUOTE_DIR)
    disk_end = quote_util.max_date_on_disk(QUOTE_DIR)
    if incremental is not None and disk_end is not None and incremental <= disk_end:
        incremental = disk_end + timedelta(days=1)
    if incremental is None:
        incremental = history_end + timedelta(days=1)

    batches = build_coverage_plan(
        [],
        indices,
        history_start=history_start,
        history_end=history_end,
        incremental_start=incremental if incremental <= history_end else None,
        covered=covered,
    )
    if not batches:
        batches = plan_quote_batches(
            indices, history_start, history_end,
            pool="INDEX_SW_BACKFILL", adjust_mode="none",
        )
    print(f"sw_indices={len(indices)} covered={len(covered & set(indices))} batches={len(batches)}", flush=True)

    saved = 0
    for batch in batches:
        dest = batch_path(batch)
        if dest.is_file() and not args.no_resume:
            try:
                quote_util.assert_batch_complete(dest, batch)
            except RuntimeError:
                pass
            else:
                print(f"skip {dest.name}")
                continue
        raw = _call(TOOL_QUOTE, {
            "securities": ",".join(batch.symbols),
            "data_type": "daily",
            "adjust_mode": batch.adjust_mode,
            "start_date": batch.start.isoformat(),
            "end_date": batch.end.isoformat(),
        })
        skipped = quote_util.skipped_codes(raw)
        if skipped and set(batch.symbols) <= skipped:
            print(f"skip-unsupported {','.join(batch.symbols)}", flush=True)
            continue
        quote_util.materialize_csv(raw, dest)
        rows = quote_util.assert_batch_complete(dest, batch, skipped)
        saved += 1
        print(f"saved {dest.name} rows={rows} estimated={batch.estimated_rows}", flush=True)
        time.sleep(0.5)

    print(json.dumps({"symbols": len(indices), "batches": len(batches), "saved": saved}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
