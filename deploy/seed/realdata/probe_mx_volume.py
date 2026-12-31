"""MX 单次调用数据量极限探测：3 只 × 3 年全历史。只读。"""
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


def main() -> None:
    import httpx

    cfg = load_mcp_servers_merged()["mx-ds-mcp"]
    url = str(cfg.get("url", ""))
    headers = dict(cfg.get("headers") or {})
    headers["Accept"] = "application/json, text/event-stream"
    headers["Content-Type"] = "application/json"

    def probe(query: str, tag: str) -> None:
        t0 = time.monotonic()
        with httpx.Client(timeout=httpx.Timeout(30.0, read=300.0), follow_redirects=True) as client:
            client.post(url, json={
                "jsonrpc": "2.0", "id": 1, "method": "initialize",
                "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                           "clientInfo": {"name": "regime-probe", "version": "1"}},
            }, headers=headers)
            r = client.post(url, json={
                "jsonrpc": "2.0", "id": 2, "method": "tools/call",
                "params": {"name": "mx_ashare_finance_data", "arguments": {"query": query}},
            }, headers=headers, timeout=300.0)
        dt = time.monotonic() - t0
        body = r.json()
        payload = json.loads("\n".join(
            str(b.get("text") or "") for b in ((body.get("result") or {}).get("content") or []) if isinstance(b, dict)
        ))
        raw = json.dumps(payload, ensure_ascii=False)
        blocks = payload.get("data") or []
        n_rows = 0
        dates_max = 0
        for b in blocks:
            cols = b.get("columns") or []
            items = b.get("items") or []
            dates = [c for c in cols[1:] if str(c)[:2] == "20"]
            dates_max = max(dates_max, len(dates))
            n_rows += len(items) * max(1, len(dates))
        print(f"[{tag}] {dt:.1f}s 包={len(raw)/1024:.0f}KB 块={len(blocks)} 指标行={sum(len(b.get('items') or []) for b in blocks)} 最大日期列={dates_max}")

    # 3 只 × 3 年全历史（生产 HISTORY_START 口径）
    probe("000001.SZ、600519.SH、300750.SZ 2023-10-09至2026-11-20 的日线收盘价，返回股票代码、交易日、收盘价",
          "3只x3年-收盘")
    # 1 只 × 3 年 OHLCV
    probe("000001.SZ 2023-10-09至2026-11-20 的日线行情，返回交易日、开盘价、最高价、最低价、收盘价、成交量、成交额",
          "1只x3年-OHLCV")


if __name__ == "__main__":
    main()
