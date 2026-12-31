"""验证 mx 批量掉标：单独查询批量中缺失的 002352.SZ 是否有数。只读。"""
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

    def call(query: str, tag: str) -> list[str]:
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
        codes = []
        for b in payload.get("data") or []:
            for it in b.get("items") or []:
                if it and "(" in str(it[0]):
                    codes.append(str(it[0]))
        print(f"[{tag}] {dt:.1f}s 返回 {len(codes)} 行")
        for c in codes[:6]:
            print(f"    {c[:130]}")
        return codes

    # 1) 单查批量中掉标的 002352.SZ
    call("顺丰控股(002352.SZ) 2026-11-16至2026-11-20 的日线收盘价，返回交易日、收盘价", "单查-002352掉标股")

    # 2) 小批量复测 4 只掉标股
    call("顺丰控股(002352.SZ)、新产业(300832.SZ)、信达证券(601059.SH)、中科星图(688361.SH) 2026-11-16至2026-11-20 的日线收盘价",
         "小批-4只掉标股")

    # 3) 329 全量再跑一次，看缺失集合是否又不同
    symbols = [s.strip() for s in Path("/tmp/mx_symbols.json").read_text().splitlines() if s.strip()]
    rows = call("、".join(symbols) + " 2026-11-16至2026-11-20 的日线收盘价，返回股票代码、交易日、收盘价", "329全量-第三次")
    got = set()
    for label in rows:
        code = label[label.rfind("(") + 1:label.rfind(")")] if "(" in label else ""
        if "." in code:
            got.add(code)
    missing = [s for s in symbols if s not in got]
    print(f"    第三次缺失 {len(missing)}: {missing[:10]}")


if __name__ == "__main__":
    main()
