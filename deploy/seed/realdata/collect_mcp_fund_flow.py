#!/usr/bin/env python3
"""个股资金流增量：Gangtise fund_flow，只补已跟踪代码。

不调用 all_market，不删除已有行。空结果不编造记录。
sch_fund_flow / pipeline MCP_FUND_FLOW 调用本脚本。

用法：
  python collect_mcp_fund_flow.py --dry-run
  python collect_mcp_fund_flow.py
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "packages"))
sys.path.insert(0, str(HERE))

from core.fund_flow import (  # noqa: E402
    ROW_CAP,
    SOURCE,
    code_index,
    incremental_window,
    parse_fund_flow_text,
    plan_batches,
)
from core.ingestion_gap import session_close  # noqa: E402
from core.mcp_config import load_mcp_servers_merged  # noqa: E402
from core.mcp_http_client import call_tool_http  # noqa: E402

SERVER = "http-service-gangtise"
TOOL = "fund_flow"


def closed_day(now: datetime | None = None):
    local = (now or datetime.now(ZoneInfo("Asia/Shanghai"))).astimezone(ZoneInfo("Asia/Shanghai"))
    return session_close(local.date(), local.hour * 60 + local.minute, "cn")


def connect():
    import pymysql

    url = os.environ.get("MYSQL_URL") or ""
    if not url:
        raise RuntimeError("需要 MYSQL_URL")
    parsed = urlparse(url)
    return pymysql.connect(
        host=parsed.hostname or "mysql",
        port=parsed.port or 3306,
        user=unquote(parsed.username or "regime"),
        password=unquote(parsed.password or ""),
        database=(parsed.path or "/regime").lstrip("/") or "regime",
        charset="utf8mb4",
        autocommit=False,
    )


def load_universe(conn) -> list[tuple[str, str, Any]]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT security_code, MAX(security_name), MAX(trade_date) "
            "FROM ods_fund_flow_daily GROUP BY security_code"
        )
        rows = cur.fetchall()
    if not rows:
        raise RuntimeError("没有已跟踪的资金流代码，不扩大到全市场")
    return [(str(row[0]), str(row[1] or ""), row[2]) for row in rows if row[0]]


def upsert(conn, rows: list[dict], names: dict[str, str]) -> int:
    if not rows:
        return 0
    sql = (
        "INSERT INTO ods_fund_flow_daily "
        "(trade_date, security_code, security_name, main_net_inflow, main_net_ratio, "
        "super_large_net, large_net, medium_net, small_net, available_at, source, data_class) "
        "VALUES (%s,%s,%s,%s,NULL,%s,%s,%s,%s,%s,%s,'PUBLIC') "
        "ON DUPLICATE KEY UPDATE "
        "main_net_inflow=VALUES(main_net_inflow), "
        "super_large_net=VALUES(super_large_net), large_net=VALUES(large_net), "
        "medium_net=VALUES(medium_net), small_net=VALUES(small_net), "
        "available_at=VALUES(available_at), source=VALUES(source), "
        "security_name=IF(VALUES(security_name)='', security_name, VALUES(security_name))"
    )
    payload = []
    for row in rows:
        day = datetime.strptime(row["trade_date"], "%Y-%m-%d")
        payload.append((
            row["trade_date"],
            row["security_code"],
            names.get(row["security_code"]) or "",
            row["main_net_inflow"],
            row["super_large_net"],
            row["large_net"],
            row["medium_net"],
            row["small_net"],
            day.replace(hour=15, minute=0, second=0),
            SOURCE,
        ))
    with conn.cursor() as cur:
        cur.executemany(sql, payload)
    conn.commit()
    return len(payload)


def touch_watermark(conn, note: str) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO ingestion_watermark "
            "(dataset, target, last_period_end, last_run_at, row_count, status, note) "
            "SELECT 'ods_fund_flow_daily', 'ALL', MAX(trade_date), NOW(), COUNT(*), 'OK', %s "
            "FROM ods_fund_flow_daily "
            "ON DUPLICATE KEY UPDATE "
            "last_period_end=VALUES(last_period_end), last_run_at=VALUES(last_run_at), "
            "row_count=VALUES(row_count), status='OK', note=VALUES(note)",
            (note[:240],),
        )
    conn.commit()


def collect(*, dry_run: bool = False) -> str:
    conn = connect()
    try:
        tracked = load_universe(conn)
        end = closed_day()
        behind = [row for row in tracked if row[2] is None or row[2] < end]
        if not behind:
            last = max(row[2] for row in tracked)
            return f"已到 {last}，最近收盘日已覆盖，无需更新"
        lasts = [row[2] for row in behind if row[2] is not None]
        if not lasts:
            raise RuntimeError("已跟踪代码没有交易日，不扩大到全市场")
        # 用最落后的那只作为起点。已追上的代码不进本轮，中途失败可以接着补。
        window = incremental_window(min(lasts), end)
        if window is None:
            return f"已到 {min(lasts)}，最近收盘日已覆盖，无需更新"
        start, end = window
        codes = [row[0] for row in behind]
        names = {row[0]: row[1] for row in behind}
        batches = plan_batches(codes, start, end)
        print(
            f"资金流 {start.isoformat()}~{end.isoformat()} "
            f"跟踪 {len(codes)} 只，{len(batches)} 批",
            flush=True,
        )
        if dry_run:
            return f"dry-run {start.isoformat()}~{end.isoformat()} {len(codes)} 只 {len(batches)} 批"
        servers = load_mcp_servers_merged()
        known = code_index(codes)
        written = 0
        for index, (chunk, win_start, win_end) in enumerate(batches, start=1):
            raw = call_tool_http(SERVER, TOOL, {
                "securities": ",".join(chunk),
                "start_date": win_start.isoformat(),
                "end_date": win_end.isoformat(),
                "limit": ROW_CAP,
            }, servers)
            text = raw if isinstance(raw, str) else str(raw)
            parsed = parse_fund_flow_text(text, known, start=win_start, end=win_end)
            wrote = upsert(conn, parsed, names)
            written += wrote
            print(
                f"资金流批次 {index}/{len(batches)} {len(chunk)} 只 "
                f"{win_start.isoformat()}~{win_end.isoformat()} 写入 {wrote} 行",
                flush=True,
            )
            if index < len(batches):
                time.sleep(0.2)
        if written == 0:
            raise RuntimeError("Gangtise 未返回资金流，未改已有行")
        note = f"Gangtise fund_flow 增量 {start.isoformat()}~{end.isoformat()} 写入 {written} 行"
        touch_watermark(conn, note)
        print(f"写入 {written} 行", flush=True)
        return note
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Gangtise 个股资金流增量")
    parser.add_argument("--dry-run", action="store_true", help="只打印窗口和批次数，不访问 MCP")
    args = parser.parse_args()
    print(collect(dry_run=args.dry_run))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
