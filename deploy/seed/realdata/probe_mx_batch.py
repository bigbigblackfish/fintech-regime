"""mx-ds-mcp 批量上限有效性测试：50 / 329 只真实标的梯度实测。

只读探测，不写任何库。标的来自 dwd.bar_daily EQUITY 活跃池。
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

SYMBOLS_FILE = Path("/tmp/mx_symbols.json")


def call_batch(client, url, headers, symbols: list[str], start: str, end: str, tag: str) -> None:
    query = (
        "、".join(symbols)
        + f" {start}至{end} 的日线收盘价，返回股票代码、交易日、收盘价"
    )
    t0 = time.monotonic()
    try:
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
        r.raise_for_status()
        body = r.json()
        result = body.get("result") or {}
        if result.get("isError"):
            print(f"[{tag}] {dt:.1f}s isError: {str(result)[:200]}")
            return
        texts = [str(b.get("text") or "") for b in (result.get("content") or []) if isinstance(b, dict)]
        payload = json.loads("\n".join(texts))
        raw_len = len(json.dumps(payload, ensure_ascii=False))
        blocks = payload.get("data") or []
        # 收集返回中出现的股票代码
        got_codes = set()
        n_items = 0
        for b in blocks:
            cols = b.get("columns") or []
            items = b.get("items") or []
            n_items += len(items)
            for c in cols:
                if isinstance(c, str) and "(" in c and ")" in c:
                    code = c[c.rfind("(") + 1:c.rfind(")")]
                    if "." in code:
                        got_codes.add(code)
            for it in items:
                if it and isinstance(it[0], str) and "(" in it[0]:
                    code = it[0][it[0].rfind("(") + 1:it[0].rfind(")")]
                    if "." in code:
                        got_codes.add(code)
        missing = [s for s in symbols if s not in got_codes]
        extra = sorted(got_codes - set(symbols))
        print(
            f"[{tag}] 请求 {len(symbols)} 只 | {dt:.1f}s | HTTP包 {raw_len / 1024:.0f}KB | "
            f"块 {len(blocks)} | 指标行 {n_items} | 返回代码 {len(got_codes)} | "
            f"缺失 {len(missing)} | 多余 {len(extra)}"
        )
        if missing:
            print(f"    缺失样例: {missing[:8]}")
        if extra:
            print(f"    多余样例: {extra[:8]}")
        # 抽查一行数值格式
        for b in blocks[:1]:
            for it in (b.get("items") or [])[:2]:
                print(f"    抽查: {json.dumps(it, ensure_ascii=False)[:150]}")
    except Exception as exc:  # noqa: BLE001
        print(f"[{tag}] FAIL {time.monotonic() - t0:.1f}s {type(exc).__name__}: {str(exc)[:200]}")


def main() -> None:
    import httpx

    symbols = [s.strip() for s in SYMBOLS_FILE.read_text().splitlines() if s.strip()]
    print(f"标的池: {len(symbols)} 只")

    cfg = load_mcp_servers_merged()["mx-ds-mcp"]
    url = str(cfg.get("url", ""))
    headers = dict(cfg.get("headers") or {})
    headers["Accept"] = "application/json, text/event-stream"
    headers["Content-Type"] = "application/json"

    with httpx.Client(timeout=httpx.Timeout(30.0, read=300.0), follow_redirects=True) as client:
        call_batch(client, url, headers, symbols[:50], "2026-11-16", "2026-11-20", "50只x5日")
        call_batch(client, url, headers, symbols, "2026-11-16", "2026-11-20", "329只x5日")
        call_batch(client, url, headers, symbols, "2026-10-09", "2026-11-20", "329只x30日")


if __name__ == "__main__":
    main()
