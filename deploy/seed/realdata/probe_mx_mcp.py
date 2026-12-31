"""mx-ds-mcp（东方财富妙想）能力探测：列工具 + 实测日线取数。

只读探测，不写任何库。
"""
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

    servers = load_mcp_servers_merged()
    cfg = servers["mx-ds-mcp"]
    url = str(cfg.get("url", ""))
    headers = dict(cfg.get("headers") or {})
    headers["Accept"] = "application/json, text/event-stream"
    headers["Content-Type"] = "application/json"

    with httpx.Client(timeout=httpx.Timeout(30.0, read=150.0), follow_redirects=True) as client:
        r = client.post(url, json={
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                       "clientInfo": {"name": "regime-probe", "version": "1"}},
        }, headers=headers)
        print(f"initialize HTTP {r.status_code}")
        r.raise_for_status()

        t0 = time.monotonic()
        r = client.post(url, json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}, headers=headers)
        dt = time.monotonic() - t0
        r.raise_for_status()
        body = r.json()
        tools = (body.get("result") or {}).get("tools") or []
        print(f"=== mx-ds-mcp 工具清单（{len(tools)} 个，tools/list {dt:.1f}s）===")
        for t in tools:
            desc = (t.get("description") or "").replace("\n", " ")[:130]
            schema_keys = list(((t.get("inputSchema") or {}).get("properties") or {}).keys())
            print(f"- {t.get('name')}  参数={schema_keys}")
            print(f"    {desc}")


if __name__ == "__main__":
    main()
