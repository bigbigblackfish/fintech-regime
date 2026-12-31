"""掉标股单查原始返回 dump：看数据是否存在、在哪一层。只读。"""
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

    for code in ["002352.SZ", "300832.SZ", "601059.SH", "688361.SH"]:
        t0 = time.monotonic()
        with httpx.Client(timeout=httpx.Timeout(30.0, read=300.0), follow_redirects=True) as client:
            client.post(url, json={
                "jsonrpc": "2.0", "id": 1, "method": "initialize",
                "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                           "clientInfo": {"name": "regime-probe", "version": "1"}},
            }, headers=headers)
            r = client.post(url, json={
                "jsonrpc": "2.0", "id": 2, "method": "tools/call",
                "params": {"name": "mx_ashare_finance_data",
                           "arguments": {"query": f"{code} 2026-11-16至2026-11-20 的日线收盘价，返回交易日、收盘价"}},
            }, headers=headers, timeout=300.0)
        dt = time.monotonic() - t0
        body = r.json()
        payload = json.loads("\n".join(
            str(b.get("text") or "") for b in ((body.get("result") or {}).get("content") or []) if isinstance(b, dict)
        ))
        blocks = payload.get("data") or []
        print(f"\n=== {code} {dt:.1f}s 块数={len(blocks)} ===")
        for b in blocks:
            cols = (b.get("columns") or [])[:4]
            items = b.get("items") or []
            print(f"  columns[:4]={cols}")
            for it in items[:3]:
                print(f"    {json.dumps(it, ensure_ascii=False)[:160]}")


if __name__ == "__main__":
    main()
