#!/usr/bin/env python3
"""P3-D3 舆情代理变量采集：东财三报表 → 仅影子表（无提升步骤）。

为什么没有提升：主链没有对应主表 —— 股东户数 / 机构调研 / 龙虎榜是
**代理变量**，不是情绪分（docs/16 §4）。词典法情绪打分主链已有
（ods_news_sentiment），备源新闻入库时已同步打分对齐。本脚本把代理
变量原料如实存档，供后续特征研究，不假装它们是主链资产。

三张报表（docs/16 §4 实测）：
- RPT_HOLDERNUMLATEST       股东户数（按季，可按 SECURITY_CODE 过滤）
- RPT_ORG_SURVEYNEW         机构调研（全市场，按 RECEIVE_START_DATE 倒序）
- RPT_DAILYBILLBOARD_DETAILSNEW 龙虎榜（全市场，按 TRADE_DATE 倒序）

用法（在项目根目录）：
  python deploy/seed/backup/collect_backup_sentiment_proxy.py --dry-run
  python deploy/seed/backup/collect_backup_sentiment_proxy.py \
      --symbols 600519.SH 000001.SZ        # HOLDER_NUM 只采指定标的
  python deploy/seed/backup/collect_backup_sentiment_proxy.py   # 全市场近端各一页
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "packages"))
sys.path.insert(0, str(ROOT / "deploy" / "seed" / "realdata"))
sys.path.insert(0, str(HERE))

from core.backup_feed.eastmoney import (SENTIMENT_PROXY_REPORTS,  # noqa: E402
                                         EastmoneyDatacenter)
from core.backup_feed.http import HttpClient  # noqa: E402
from shadow_mysql import connect, ensure_shadow_tables  # noqa: E402
from update_orchestrator import close_batch, new_batch  # noqa: E402

SHADOW = "ods_sentiment_proxy_backup"


def _event_date(raw) -> date | None:
    try:
        return date.fromisoformat(str(raw or "")[:10])
    except ValueError:
        return None


def collect(conn, *, symbols: list[str], page_size: int,
            dry_run: bool) -> int:
    dc = EastmoneyDatacenter(client=HttpClient())

    jobs: list[tuple[str, dict, list[dict]]] = []
    # 1) HOLDER_NUM：给了 symbols 才按标的过滤；否则跳过（全市场股东户数量太大）
    if symbols:
        spec = SENTIMENT_PROXY_REPORTS["HOLDER_NUM"]
        for std in symbols:
            rows = dc.get_report(
                spec["report_name"], sort_columns=spec["sort_columns"],
                page_size=1,
                filter_expr=f'(SECURITY_CODE="{std.split(".")[0]}")')
            if rows:
                jobs.append(("HOLDER_NUM", spec, rows))
    # 2) ORG_SURVEY / 3) BILLBOARD：全市场近端各一页，控制请求量防限流
    for key in ("ORG_SURVEY", "BILLBOARD"):
        spec = SENTIMENT_PROXY_REPORTS[key]
        rows = dc.get_report(spec["report_name"], sort_columns=spec["sort_columns"],
                             page_size=page_size)
        if rows:
            jobs.append((key, spec, rows))

    total = sum(len(rows) for _, _, rows in jobs)
    print(f"[info] 三类代理变量共命中 {total} 行"
          f"（HOLDER_NUM {len(symbols)} 标的 × 1 期 + 调研/龙虎榜各 1 页）")
    if not total:
        print("[warn] 全部为 0 行 —— 源可能限流或改版，如实记录不补数")
        return 0
    if dry_run:
        for ptype, spec, rows in jobs:
            for r in rows[:3]:
                code = r.get("SECURITY_CODE") or ""
                print(f"[dry] {ptype} {code} {spec['metric_name']}: "
                      f"{json.dumps({k: r[k] for k in list(r)[:6]}, ensure_ascii=False)[:120]}")
        return 0

    ensure_shadow_tables(conn)
    written = 0
    with conn.cursor() as cur:
        for ptype, spec, rows in jobs:
            for r in rows:
                event = _event_date(r.get(spec["date_field"]))
                code = str(r.get("SECURITY_CODE") or "")[:12]
                if not event or not code:
                    continue   # 无代码 / 无日期的行不存（不猜）
                value = r.get(spec["metric"])
                if value is None and ptype == "BILLBOARD":
                    value = 1   # 龙虎榜一行 = 上榜一次；EXPLANATION 留在 raw_json
                cur.execute(
                    f"INSERT INTO {SHADOW} (proxy_type, security_code, event_date, "
                    "metric, value, raw_json) VALUES (%s,%s,%s,%s,%s,%s)",
                    (ptype, code, event, spec["metric_name"], value,
                     json.dumps(r, ensure_ascii=False)),
                )
                written += 1
    conn.commit()
    return written


def main() -> int:
    ap = argparse.ArgumentParser(description="备源舆情代理变量（仅影子存档）")
    ap.add_argument("--symbols", nargs="*",
                    help="HOLDER_NUM 按标的过滤（标准代码）；不传则跳过该类")
    ap.add_argument("--page-size", type=int, default=50,
                    help="调研/龙虎榜每页行数（默认 50，限流友好）")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    conn = connect()
    try:
        written = collect(conn, symbols=args.symbols or [],
                          page_size=args.page_size, dry_run=args.dry_run)
        if args.dry_run:
            return 0
        bid = new_batch("INCREMENTAL", "backup-runner", "manual")
        close_batch(
            bid, "SUCCEEDED",
            rows_in=written, rows_written=written, rows_rejected=0,
            message=(f"backup链路舆情代理：影子存档 {written} 行"
                     "（代理变量非情绪分，无主表对应，设计上不提升）"),
        )
        print(f"[ok] 影子存档 {written} 行；批次 {bid}")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())