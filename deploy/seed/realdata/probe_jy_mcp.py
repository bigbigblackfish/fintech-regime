"""JY-MCP 能力探测（裸 JSON-RPC 版）：列工具 + 实测日线取数延迟。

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

from core.mcp_config import load_mcp_servers  # noqa: E402


def main() -> None:
    import httpx

    cfg = load_mcp_servers()["http-service-JY"]
    url = str(cfg.get("url", ""))
    headers = dict(cfg.get("headers") or {})
    headers["Accept"] = "application/json, text/event-stream"
    headers["Content-Type"] = "application/json"

    def rpc(method: str, params: dict | None = None, id_: int = 1):
        payload = {
            "jsonrpc": "2.0",
            "id": id_,
            "method": method,
            "params": params or {},
        }
        r = client.post(url, json=payload, headers=headers)
        r.raise_for_status()
        ctype = (r.headers.get("content-type") or "").lower()
        text = r.text or ""
        if "text/event-stream" in ctype or text.lstrip().startswith("event:"):
            data = "".join(
                ln[5:].strip() for ln in text.splitlines() if ln.startswith("data:")
            )
            return json.loads(data)
        return r.json()

    with httpx.Client(timeout=httpx.Timeout(30.0, read=180.0), follow_redirects=True) as client:
        t0 = time.monotonic()
        init = rpc("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "regime-probe", "version": "1"},
        })
        print(f"initialize ok {time.monotonic() - t0:.1f}s")

        t0 = time.monotonic()
        body = rpc("tools/list", id_=2)
        dt = time.monotonic() - t0
        tools = (body.get("result") or {}).get("tools") or []
        print(f"=== JY 网关工具清单（{len(tools)} 个，tools/list {dt:.1f}s）===")
        for t in tools:
            desc = (t.get("description") or "").replace("\n", " ")[:110]
            print(f"- {t.get('name')}: {desc}")

        print("\n=== 实测 MacroIndustryData（生产措辞：美元中间价 11-16~11-20）===")
        t0 = time.monotonic()
        body = rpc("tools/call", {
            "name": "MacroIndustryData",
            "arguments": {
                "query": "汇率中间价:美元兑人民币:期末值:日 在 2026-11-16 至 2026-11-20 期间的日频时间序列，返回日期与数值",
            },
        }, id_=3)
        dt = time.monotonic() - t0
        _dump(body, dt, "MacroIndustryData")

        print("\n=== 实测 FinQuery：单只股票日线（平安银行 11-16~11-20）===")
        t0 = time.monotonic()
        body = rpc("tools/call", {
            "name": "FinQuery",
            "arguments": {
                "query": "平安银行(000001.SZ) 2026-11-16 至 2026-11-20 的日线行情，返回交易日、开盘价、最高价、最低价、收盘价、成交量",
            },
        }, id_=4)
        dt = time.monotonic() - t0
        _dump(body, dt, "FinQuery-单股")

        print("\n=== 实测 FinQuery：多只股票日线（3 只 × 5 日）===")
        t0 = time.monotonic()
        body = rpc("tools/call", {
            "name": "FinQuery",
            "arguments": {
                "query": "平安银行(000001.SZ)、贵州茅台(600519.SH)、宁德时代(300750.SZ) 2026-11-16 至 2026-11-20 的日线行情收盘价，返回交易日与收盘价",
            },
        }, id_=5)
        dt = time.monotonic() - t0
        _dump(body, dt, "FinQuery-多股")

        print("\n=== 实测 FinQuery：指数日线（沪深300 11-16~11-20）===")
        t0 = time.monotonic()
        body = rpc("tools/call", {
            "name": "FinQuery",
            "arguments": {
                "query": "沪深300指数(000300.SH) 2026-11-16 至 2026-11-20 的日线行情，返回交易日、收盘价、成交量",
            },
        }, id_=6)
        dt = time.monotonic() - t0
        _dump(body, dt, "FinQuery-指数")


def _dump(body: dict, dt: float, tag: str) -> None:
    result = body.get("result") or {}
    texts = [
        str(b.get("text") or "")
        for b in (result.get("content") or [])
        if isinstance(b, dict)
    ]
    text = "\n".join(texts)
    lines = [ln for ln in text.splitlines() if ln.strip()]
    print(f"[{tag}] 耗时 {dt:.1f}s isError={result.get('isError')} 返回 {len(lines)} 非空行")
    for ln in lines[:12]:
        print("  " + ln[:150])
    if len(lines) > 12:
        print(f"  ...（共 {len(lines)} 行）")


if __name__ == "__main__":
    main()
