#!/usr/bin/env python3
"""P2-D1 跨资产备源采集：腾讯外盘/汇率快照 → 影子表 ods.market_bar_backup。

零侵入（同 P0/P1）：不 import 采集主链模块、不写主表，只进影子表；
提升语义升级 —— 本脚本所有行带 FLAG_APPROX_PROXY（bit4，口径近似），
promote_backup.py 的自动白名单（quality_flags=0）**不会提升它们**：
- hf_GC 是 COMEX 期金，主链 1330025173 是伦敦金现货；
- hf_OIL 是 ICE 布伦特期货，主链 1085340045 是布伦特现货；
- hf_CAD 伦铜贴近 LME 现货（实测差 0.004%）但非同一口径；
- whUSDCNY 是在岸市场价，主链 110253785 是央行中间价；
- 中债国债收益率（600020005/600020009）腾讯无接口，无备源，如实拒绝。
是否把代理序列提升进主表必须人工确认基差后另行决策，不在代码里默认放行。

诚实边界（都会写进批次 message）：
- 快照只有「源侧最新一天」，历史缺口（如 10-06、10-07）补不了，如实列出；
- 快照采集时外盘未收线，close 是采集时刻价而非官方收盘；
- available_at 取真实采集时刻（不是 15:00 规则 —— 外盘 15:00 CST 远未收线，
  用固定时刻会伪造 PIT）。

用法（在项目根目录）：
  python deploy/seed/backup/collect_backup_crossasset.py --dry-run
  python deploy/seed/backup/collect_backup_crossasset.py
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "packages"))
sys.path.insert(0, str(ROOT / "deploy" / "seed" / "realdata"))
sys.path.insert(0, str(HERE))

from core.adapters import bar_ods_row, quote_row_to_bar  # noqa: E402
from core.history_window import DEFAULT_HISTORY_MONTHS, history_start  # noqa: E402
from core.backup_feed.http import HttpClient  # noqa: E402
from core.backup_feed.quality import FLAG_APPROX_PROXY, validate_bar  # noqa: E402
from core.backup_feed.tcsnap import (CROSSASSET_MAP,  # noqa: E402
                                     TencentSnapshotSource, snapshot_to_bar)
from update_orchestrator import ch, close_batch, mysql, new_batch  # noqa: E402

TARGETS_FILE = ROOT / "configs" / "crossasset_targets.json"
SHADOW = "ods.market_bar_backup"
MAIN = "ods.market_bar"


def load_targets() -> list[dict]:
    cfg = json.loads(TARGETS_FILE.read_text(encoding="utf-8"))
    return cfg.get("indicators") or []


def _sql_str(value: str) -> str:
    return "'" + str(value).replace("\\", "\\\\").replace("'", "\\'") + "'"


def per_symbol_latest(symbols: list[str], floor: date) -> dict[str, date]:
    """只读窗口内目标代码的最新交易日。不用数据集级 ALL 水位。"""
    if not symbols:
        return {}
    lit = ",".join(_sql_str(s) for s in symbols)
    raw = ch(
        f"SELECT symbol, toString(max(trade_date)) FROM {MAIN} "
        f"WHERE is_real=1 AND trade_date >= '{floor.isoformat()}' "
        f"AND symbol IN ({lit}) GROUP BY symbol"
    )
    latest: dict[str, date] = {}
    for line in raw.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2 and parts[1]:
            latest[parts[0]] = date.fromisoformat(parts[1])
    return latest


def collect(*, dry_run: bool, months: int = DEFAULT_HISTORY_MONTHS) -> int:
    targets = load_targets()
    symbols = [f"JY:{item['code']}" for item in targets if item.get("code")]
    floor = history_start(datetime.now(ZoneInfo("Asia/Shanghai")).date(), months)
    print(f"[info] 跨资产 {len(symbols)} 条，行情查询自 {floor.isoformat()} 起")
    latest = per_symbol_latest(symbols, floor)
    source = TencentSnapshotSource(client=HttpClient())

    wanted_codes = {m.tencent_code for m in CROSSASSET_MAP.values() if m.tencent_code}
    snaps = source.fetch(sorted(wanted_codes))
    now = datetime.now().replace(microsecond=0)

    plan: list[dict] = []
    refused: list[str] = []
    unfillable: list[str] = []
    for t in targets:
        jy = t["code"]
        symbol = f"JY:{jy}"
        mapping = CROSSASSET_MAP.get(jy)
        if mapping is None or mapping.tencent_code is None:
            refused.append(f"{symbol} {t['name']}: {mapping.caveat if mapping else '未映射'}")
            continue
        snap = snaps.get(mapping.tencent_code)
        if snap is None:
            unfillable.append(f"{symbol}: 快照缺行（{mapping.tencent_code}）")
            continue
        wm = latest.get(symbol)
        if wm is not None and snap.trade_date <= wm:
            continue  # 源侧日期不新于水位，无需补
        if wm is not None:
            gap_days = [d for d in _dates_between(wm, snap.trade_date)
                        if d != snap.trade_date]
            if gap_days:
                unfillable.append(
                    f"{symbol}: {gap_days[0]} ~ {gap_days[-1]} 共 {len(gap_days)} 天"
                    "无法回补（快照只给最新一天）")
        # 边界校验：收盘价必须落在 selection 配置的 [lo, hi] 内
        if not (float(t["lo"]) <= snap.price <= float(t["hi"])):
            unfillable.append(
                f"{symbol} {snap.trade_date} close={snap.price} 越界"
                f"[{t['lo']},{t['hi']}]，拒收")
            continue
        plan.append({"target": t, "mapping": mapping, "snap": snap})

    print(f"[info] 跨资产 {len(targets)} 条目标：可补 {len(plan)}，"
          f"拒绝 {len(refused)}，留缺口 {len(unfillable)}")
    for line in refused:
        print(f"[refuse] {line}")
    for line in unfillable:
        print(f"[gap] {line}")
    if dry_run:
        for p in plan:
            print(f"[dry] JY:{p['target']['code']} {p['snap'].trade_date} "
                  f"close={p['snap'].price} {p['target']['unit']} "
                  f"({p['mapping'].caveat})")
        return 0

    import collect_backup_market as market  # 复用影子表建表与插入，零复制粘贴
    market.ensure_shadow_table()

    rows: list[dict] = []
    for p in plan:
        t, mapping, snap = p["target"], p["mapping"], p["snap"]
        symbol = f"JY:{t['code']}"
        bar = snapshot_to_bar(mapping, snap)
        flags, reason = validate_bar({**bar, "available_at": now})
        if flags:
            print(f"[gate] {symbol} {snap.trade_date} quality_flags={flags} {reason}"
                  " —— 连近似行都不合格，跳过")
            continue
        record = {
            "symbol": symbol, "trade_date": bar["trade_date"].isoformat(),
            "open": bar["open"], "high": bar["high"], "low": bar["low"],
            "close": bar["close"], "volume": 0,
            "asset_type": t["asset_class"], "source": "BACKUP_TENCENT_SNAP",
            "available_at": now.strftime("%Y-%m-%d %H:%M:%S"),
        }
        udm = quote_row_to_bar(record)
        ods = bar_ods_row(
            udm, amount=0, turnover_rate=0, adj_factor=1, adj_mode="raw",
            lineage_key=f"backup:tencent_snap:{symbol}",
        )
        # 口径近似位必须置上：自动白名单不提升，人工确认基差后另行处理
        ods["quality_flags"] = FLAG_APPROX_PROXY
        rows.append(ods)

    written = market.shadow_insert(rows)
    bid = new_batch("INCREMENTAL", "backup-runner", "manual")
    close_batch(
        bid, "SUCCEEDED",
        rows_in=len(plan), rows_written=written, rows_rejected=len(rows) - written,
        message=(f"backup链路跨资产：快照补 {written} 行（全部带 APPROX_PROXY 位，"
                 f"不自动提升）；拒绝 {len(refused)} 条（含中债无备源）；"
                 f"历史缺口 {len(unfillable)} 处如实留空；"
                 f"close 为 {now:%H:%M} 采集时刻价非官方收盘"),
        date_to=max((p['snap'].trade_date.isoformat() for p in plan), default=None),
    )
    print(f"[ok] 影子表写入 {written} 行（quality_flags={FLAG_APPROX_PROXY}，"
          "不会进自动提升白名单）；批次 " + bid)
    return 0


def _dates_between(start: date, end: date) -> list[date]:
    from datetime import timedelta
    out, cur = [], start + timedelta(days=1)
    while cur < end:
        out.append(cur)
        cur += timedelta(days=1)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="备源跨资产采集（腾讯快照→影子表）")
    ap.add_argument("--months", type=int, default=DEFAULT_HISTORY_MONTHS,
                    help="查询最近几个月，默认 12，最大 36")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    return collect(dry_run=args.dry_run, months=args.months)


if __name__ == "__main__":
    raise SystemExit(main())