#!/usr/bin/env python3
"""一次性复核：JY / Wind / MX 宏观 MCP 对日频中债与月频 CPI 是否有数。

不写库；输出摘要（不含口令）。用法：
  docker exec ingestion-worker python /workspace/deploy/seed/realdata/_probe_macro_mcp.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "packages"))
sys.path.insert(0, str(HERE))

from core.mcp_config import load_mcp_servers_merged  # noqa: E402
from core.mcp_http_client import call_tool_http  # noqa: E402


def _summarize(label: str, payload) -> None:
    print(f"\n=== {label} ===")
    if payload is None:
        print("payload: None")
        return
    if isinstance(payload, str):
        text = payload.strip()
        print(f"type=str len={len(text)} head={text[:240]!r}")
        return
    if isinstance(payload, dict):
        keys = list(payload.keys())[:12]
        print(f"type=dict keys={keys}")
        # JY 常见 results[].table_markdown
        results = payload.get("results")
        if isinstance(results, list) and results:
            print(f"results={len(results)}")
            first = results[0] if isinstance(results[0], dict) else {}
            md = first.get("table_markdown") if isinstance(first, dict) else None
            if isinstance(md, str):
                lines = [ln for ln in md.splitlines() if ln.strip()]
                print(f"table_markdown lines={len(lines)}")
                for ln in lines[:4]:
                    print("  ", ln[:160])
                if len(lines) > 4:
                    print("  ...")
                    for ln in lines[-2:]:
                        print("  ", ln[:160])
            else:
                print("first_result_keys=", list(first.keys())[:10] if isinstance(first, dict) else type(first))
        # Wind EDB 常见 metrics
        metrics = payload.get("metrics") or payload.get("data")
        if isinstance(metrics, list) and metrics:
            print(f"metrics/list={len(metrics)}")
            m0 = metrics[0]
            if isinstance(m0, dict):
                print("m0_keys=", list(m0.keys())[:12])
                series = m0.get("data") or m0.get("values") or m0.get("series")
                if isinstance(series, list):
                    print(f"series_len={len(series)} head={series[:2]} tail={series[-2:]}")
        if "error" in payload:
            print("error=", str(payload.get("error"))[:200])
        # 截断整包键提示
        raw = json.dumps(payload, ensure_ascii=False, default=str)
        print(f"json_len={len(raw)}")
        return
    if isinstance(payload, list):
        print(f"type=list n={len(payload)} head={payload[:2]!r}")
        return
    print(f"type={type(payload).__name__} repr={repr(payload)[:240]}")


def main() -> int:
    servers = load_mcp_servers_merged()
    needed = ("http-service-JY", "wind-economic", "mx-ds-mcp")
    print("registered:", {k: bool(servers.get(k)) for k in needed})
    for k in needed:
        if k not in servers:
            print(f"MISSING server {k}")

    probes = [
        (
            "JY MacroIndustryData 日频中债10Y",
            "http-service-JY",
            "MacroIndustryData",
            {
                "query": (
                    "查询指标 600020013「中国:中债国债到期收益率:10年期限:当期值:日」"
                    "在 2026-09-01 至 2026-10-30 期间的日频时间序列，返回日期与数值"
                )
            },
        ),
        (
            "JY MacroIndustryData 月频CPI",
            "http-service-JY",
            "MacroIndustryData",
            {
                "query": (
                    "查询指标 110255493「中国CPI同比」"
                    "在 2026-01-01 至 2026-10-30 期间的月度时间序列，返回日期与数值"
                )
            },
        ),
        (
            "Wind query_economic_indicator_data 日频10Y(S0059749)",
            "wind-economic",
            "query_economic_indicator_data",
            {
                "question": (
                    "提取指标代码 S0059749 中国10年国债收益率 "
                    "从2026-09-01到2026-10-30的日度数据"
                ),
                "beginDate": "2026-09-01",
                "endDate": "2026-10-30",
            },
        ),
        (
            "MX mx_macro_data 中债10年",
            "mx-ds-mcp",
            "mx_macro_data",
            {"query": "中国10年期国债到期收益率 2026年9月至10月日度数据"},
        ),
    ]

    ok = 0
    for label, server, tool, args in probes:
        if server not in servers:
            print(f"\n=== {label} ===\nSKIP: server not registered")
            continue
        try:
            payload = call_tool_http(server, tool, args, servers)
            _summarize(label, payload)
            ok += 1
        except Exception as exc:  # noqa: BLE001
            print(f"\n=== {label} ===")
            print(f"FAIL: {type(exc).__name__}: {str(exc)[:400]}")
    print(f"\n[done] succeeded_calls={ok}/{len(probes)}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
