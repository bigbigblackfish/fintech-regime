#!/usr/bin/env python3
"""MCP 链路健康检查执行器（docs/35 · sch_mcp_health → pipeline MCP_HEALTH）。

薄编排：加载/节流/探测/写表/清理全部在 packages/core/mcp_health.py。
--once 单轮退出，由 ingestion_runner 起子进程调用（trace_id 经 REGIME_JOB_ID 关联）。

观测语义：探测到链路失败不算作业失败（那是被观测对象的故障，不是本任务故障）；
作业 message 汇报 ok/fail/skipped。真实探测每周一轮（7 天节流），其余轮次空跑清理。
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "packages"))
sys.path.insert(0, str(HERE))

from core.mcp_config import ensure_repo_env  # noqa: E402

ensure_repo_env()

import argparse  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="MCP 链路健康检查（每周节流探测）")
    ap.add_argument("--once", action="store_true", help="单轮执行后退出（runner/手动共用）")
    ap.add_argument("--no-throttle", action="store_true",
                    help="跳过 7 天节流，立即探测（仅手动排障用，勿入计划）")
    args = ap.parse_args()
    if not args.once and not args.no_throttle:
        args.once = True  # 默认单轮：本脚本没有常驻模式

    from core.mcp_health import run_weekly_probe
    from core.run_log import emit

    summary = run_weekly_probe(skip_throttle=args.no_throttle)

    message = (
        f"mcp_health ok={summary['ok']} fail={summary['failed']} "
        f"skipped={summary['skipped']} cleaned={summary['cleaned']}"
    )
    print(message)
    if summary["failures"]:
        for line in summary["failures"][:5]:
            print("  -", line[:120])
    try:
        emit(
            "ingestion",
            "WARN" if summary["failed"] else "INFO",
            "probe",
            message,
            trace_id=(Path(__file__).name),
            actor="mcp-health-runner",
            write_minio=False,
        )
    except Exception:  # noqa: BLE001 — run_log fail-open
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
