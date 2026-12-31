"""mx-ds-mcp 日线取数实测（裸 JSON-RPC，与 collect_mcp_macro 同路径）。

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


def parse_body(r):
    ctype = (r.headers.get("content-type") or "").lower()
    text = r.text or ""
    if "text/event-stream" in ctype or text.lstrip().startswith("event:"):
        data = "".join(ln[5:].strip() for ln in text.splitlines() if ln.startswith("data:"))
        return json.loads(data)
    return r.json()


def main() -> None:
    import httpx

    servers = load_mcp_servers_merged()
    cfg = servers["mx-ds-mcp"]
    url = str(cfg.get("url", ""))
    headers = dict(cfg.get("headers") or {})
    headers["Accept"] = "application/json, text/event-stream"
    headers["Content-Type"] = "application/json"

    def call(tool: str, query: str) -> None:
        t0 = time.monotonic()
        try:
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
            r.raise_for_status()
            body = parse_body(r)
            result = body.get("result") or {}
            if result.get("isError"):
                print(f"\n=== {tool} FAIL {dt:.1f}s isError ===")
                print(str(result)[:300])
                return
            texts = [str(b.get("text") or "") for b in (result.get("content") or []) if isinstance(b, dict)]
            text = "\n".join(texts)
            try:
                payload = json.loads(text)
            except json.JSONDecodeError:
                payload = text
            _summarize(tool, dt, payload)
        except Exception as exc:  # noqa: BLE001
            print(f"\n=== {tool} FAIL {time.monotonic() - t0:.1f}s ===")
            print(f"{type(exc).__name__}: {str(exc)[:300]}")

    call("mx_ashare_finance_data",
         "平安银行(000001.SZ)、贵州茅台(600519.SH)、宁德时代(300750.SZ) 2026-10-09至2026-11-20 的日线行情，返回股票代码、交易日、开盘价、最高价、最低价、收盘价、成交量")
    call("mx_ashare_finance_data",
         "招商银行、五粮液、隆基绿能、比亚迪、长江电力、中国平安、中信证券、海天味业、恒瑞医药、工业富联 2026-11-16至2026-11-20 的日线收盘价，返回股票代码、交易日、收盘价")
    call("mx_index_block_finance_data",
         "沪深300指数 2026-10-09至2026-11-20 的日行情，返回交易日、收盘点数、成交量")
    call("mx_comprehensive_finance_data",
         "伦敦金现货 2026-10-09至2026-11-20 的日频价格，返回日期与收盘价")
    call("mx_macro_data",
         "中国10年期国债到期收益率 2026-10-09至2026-11-20 日度数据，返回日期与数值")


def _summarize(tag: str, dt: float, payload) -> None:
    print(f"\n=== [{tag}] {dt:.1f}s ===")
    if isinstance(payload, dict):
        results = payload.get("results")
        if isinstance(results, list) and results:
            apis = [r.get("api_name") for r in results if isinstance(r, dict)]
            print(f"结果集 {len(results)} 个: {apis}")
            for item in results:
                if not isinstance(item, dict):
                    continue
                md = item.get("table_markdown") or ""
                rows = [ln for ln in md.splitlines() if ln.strip()]
                print(f"-- api={item.get('api_name')} 行数={len(rows)}")
                for ln in rows[:6]:
                    print("   " + ln[:180])
                if len(rows) > 6:
                    print(f"   ...（共 {len(rows)} 行，末行: {rows[-1][:120]}）")
            return
        print(f"keys={list(payload.keys())[:10]}")
        print(json.dumps(payload, ensure_ascii=False, default=str)[:400])
        return
    text = str(payload)
    lines = [ln for ln in text.splitlines() if ln.strip()]
    print(f"非JSON 非空行={len(lines)}")
    for ln in lines[:6]:
        print("  " + ln[:180])


if __name__ == "__main__":
    main()
