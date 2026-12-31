"""mx-ds-mcp OHLCV 完整性细查：全量 dump 单股与多股结构。只读。"""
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

    def call(tool: str, query: str, tag: str) -> None:
        t0 = time.monotonic()
        with httpx.Client(timeout=httpx.Timeout(30.0, read=150.0), follow_redirects=True) as client:
            client.post(url, json={
                "jsonrpc": "2.0", "id": 1, "method": "initialize",
                "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                           "clientInfo": {"name": "regime-probe", "version": "1"}},
            }, headers=headers)
            r = client.post(url, json={
                "jsonrpc": "2.0", "id": 2, "method": "tools/call",
                "params": {"name": tool, "arguments": {"query": query}},
            }, headers=headers)
        dt = time.monotonic() - t0
        body = r.json()
        result = body.get("result") or {}
        texts = [str(b.get("text") or "") for b in (result.get("content") or []) if isinstance(b, dict)]
        try:
            payload = json.loads("\n".join(texts))
        except json.JSONDecodeError:
            print(f"[{tag}] {dt:.1f}s 非JSON")
            return
        print(f"\n=== [{tag}] {dt:.1f}s ===")
        blocks = payload.get("data") or []
        print(f"data 块数={len(blocks)}")
        for i, b in enumerate(blocks):
            cols = b.get("columns") or []
            items = b.get("items") or []
            print(f"-- 块{i}: columns={len(cols)} 项={len(items)}")
            print(f"   columns 前6: {cols[:6]}")
            for it in items[:4]:
                print(f"   item: {json.dumps(it, ensure_ascii=False)[:220]}")
            if len(items) > 4:
                print(f"   ...（共 {len(items)} 项）")
            if i >= 2:
                print("   （仅展示前3块）")
                break

    call("mx_ashare_finance_data",
         "平安银行(000001.SZ) 2026-11-16至2026-11-20 的日线行情（前复权），返回交易日、开盘价、最高价、最低价、收盘价、成交量、成交额",
         "单股-OHLCV-前复权")
    call("mx_ashare_finance_data",
         "平安银行、贵州茅台、宁德时代 2026-11-18至2026-11-20 的日线行情，返回股票代码、交易日、开盘价、最高价、最低价、收盘价、成交量",
         "3股-OHLCV")


if __name__ == "__main__":
    main()
