"""落后标的定点补试：601059.SH + 3 指数，走与生产一致的查询。只读。"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

for _p in (Path("/workspace/packages"), Path("/app"), Path("/app/packages")):
    if (_p / "core" / "mcp_config.py").is_file():
        if str(_p) not in sys.path:
            sys.path.insert(0, str(_p))
        break

from core.mcp_config import load_mcp_servers_merged  # noqa: E402
from core.mcp_fallback import mx_kline_rows_multi  # noqa: E402
from core.mcp_http_client import call_tool_http  # noqa: E402


def main() -> None:
    servers = load_mcp_servers_merged()
    targets = [
        ("mx_ashare_finance_data", "601059.SH 2026-10-10至2026-11-20 的日线行情，返回交易日、开盘价、最高价、最低价、收盘价、成交量、成交额", "601059.SH"),
        ("mx_index_block_finance_data", "000919.SH 2026-10-10至2026-11-20 的日行情，返回交易日、开盘价、最高价、最低价、收盘价、成交量、成交额", "000919.SH"),
        ("mx_index_block_finance_data", "000922.SH 2026-10-10至2026-11-20 的日行情，返回交易日、开盘价、最高价、最低价、收盘价、成交量、成交额", "000922.SH"),
        ("mx_index_block_finance_data", "000998.SH 2026-10-10至2026-11-20 的日行情，返回交易日、开盘价、最高价、最低价、收盘价、成交量、成交额", "000998.SH"),
    ]
    for tool, query, sym in targets:
        t0 = time.monotonic()
        try:
            payload = call_tool_http("mx-ds-mcp", tool, {"query": query}, servers)
            rows = [r for r in mx_kline_rows_multi(payload) if r["security_code"] == sym]
            if rows:
                days = sorted(r["date"] for r in rows)
                print(f"[{sym}] {time.monotonic()-t0:.1f}s 行={len(rows)} {days[0]}~{days[-1]} 收盘样例={rows[-1]['收盘价']}")
            else:
                print(f"[{sym}] {time.monotonic()-t0:.1f}s 空")
        except Exception as exc:  # noqa: BLE001
            print(f"[{sym}] FAIL {type(exc).__name__}: {str(exc)[:120]}")


if __name__ == "__main__":
    main()
