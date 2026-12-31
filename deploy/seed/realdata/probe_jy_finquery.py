"""JY-MCP FinQuery 日线完整性验证：打印完整 markdown 表格。"""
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

from core.mcp_config import load_mcp_servers  # noqa: E402


def main() -> None:
    import httpx

    cfg = load_mcp_servers()["http-service-JY"]
    url = str(cfg.get("url", ""))
    headers = dict(cfg.get("headers") or {})
    headers["Accept"] = "application/json, text/event-stream"
    headers["Content-Type"] = "application/json"

    def call(query: str, tag: str) -> None:
        payload = {
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": "FinQuery", "arguments": {"query": query}},
        }
        t0 = time.monotonic()
        with httpx.Client(timeout=httpx.Timeout(30.0, read=180.0), follow_redirects=True) as client:
            client.post(url, json={
                "jsonrpc": "2.0", "id": 1, "method": "initialize",
                "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                           "clientInfo": {"name": "regime-probe", "version": "1"}},
            }, headers=headers)
            r = client.post(url, json=payload, headers=headers)
        dt = time.monotonic() - t0
        body = r.json()
        result = (body.get("result") or {})
        text = "\n".join(
            str(b.get("text") or "") for b in (result.get("content") or []) if isinstance(b, dict)
        )
        try:
            data = json.loads(text)
            for item in data.get("results") or []:
                print(f"\n=== [{tag}] {dt:.1f}s api={item.get('api_name')} ===")
                md = item.get("table_markdown") or ""
                rows = [ln for ln in md.splitlines() if ln.strip()]
                print(f"行数 {len(rows)}（含表头）")
                for ln in rows[:12]:
                    print(ln[:200])
                if len(rows) > 12:
                    print(f"...（共 {len(rows)} 行）")
        except json.JSONDecodeError:
            print(f"[{tag}] {dt:.1f}s 非JSON: {text[:300]}")

    call("平安银行(000001.SZ) 2026-11-16 至 2026-11-20 的日线行情，返回交易日、开盘价、最高价、最低价、收盘价、成交量", "单股-5日")
    call("平安银行(000001.SZ) 2026-10-09 至 2026-11-20 的日线行情，返回交易日、收盘价", "单股-30日")
    call("沪深300指数(000300.SH) 2026-10-09 至 2026-11-20 的日行情，返回交易日、收盘价、成交量", "指数-30日")


if __name__ == "__main__":
    main()
