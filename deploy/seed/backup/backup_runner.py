#!/usr/bin/env python3
"""备源链路自动调度入口：把 P1~P3 的七个采集步骤编排成一次可无人值守的运行。

为什么独立成 runner 而不进 ingestion_job 队列（docs/17 零侵入原则）：
- 主链队列的 pipeline 是固定枚举（INCREMENTAL/FULL/MCP_* 等），加备源类型
  必须改 pipeline_task1 / mcp_scheduler / 表结构 —— 那就不是「备源不动主链」了；
- 主链的队列消费进程 ingestion_runner 本身还没有容器（docs/09 §6 已知缺口），
  排队等于不执行；备源挂本机 crontab 反而立即可用、日志可见。

编排顺序（有依赖关系，不是任意次序）：
1. calendar   深交所日历补 dim_calendar（后续步骤的「应有交易日」基准）
1.5 csi_index 三支中证 .CSI 指数腾讯补位 → 影子表（WIND 断流后的兜底，
              紧挨 equity 步之前，让 equity 步末尾的 --promote 一并提升）
2. equity     EQUITY 缺口采集 → 白名单提升（当日 15:00 收盘后数据）
3. crossasset 跨资产快照 → 仅影子表（APPROX_PROXY 行**设计上不自动提升**，
              基差需人工确认后手动清位走 promote_backup.py，本 runner 不碰）
4. macro      东财宏观 → 影子表 → 白名单提升缺失期
5. news       新浪滚动 → 影子表 → 白名单提升缺失 doc_id（含情感）
6. proxy      舆情代理变量 → 仅影子存档（无主表，设计上无提升）
7. reports    东财研报 → 合规闸审计 → MinIO → 影子表 → 白名单提升
              （每篇 100% 留审计编号；ANALYST_PASSWORD 缺失或合规服务不可用时
              该篇自动放弃，fail-closed；观察池在 configs/backup_watchlist.json）

单步失败不影响后续步骤（这正是当初把 5 个脚本拆开的原因），各步独立记
ingestion_batch。全部为幂等操作：主链已补上的数据自动零操作。

用法：
  python deploy/seed/backup/backup_runner.py --once          # 跑一轮（cron 用这个）
  python deploy/seed/backup/backup_runner.py --once --only news   # 只跑单步
  python deploy/seed/backup/backup_runner.py --list          # 列出各步骤
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PY = sys.executable
WATCHLIST = ROOT / "configs" / "backup_watchlist.json"

# (步骤名, 说明, 是否产生主表写入)
STAGES: list[tuple[str, str, bool]] = [
    ("calendar", "深交所日历补 dim_calendar", False),
    ("csi_index", "三支中证 .CSI 指数腾讯补位（影子表，随 equity 步白名单提升）", True),
    ("equity", "EQUITY 缺口采集 + 白名单提升", True),
    ("crossasset", "跨资产快照 → 仅影子表（不提升，设计如此）", False),
    ("macro", "东财宏观 → 影子表 + 白名单提升", True),
    ("news", "新浪新闻 → 影子表 + 白名单提升（含情感）", True),
    ("proxy", "舆情代理变量 → 仅影子存档", False),
    ("reports", "东财研报 → 合规闸 → MinIO + 白名单提升", True),
]


def _run(cmd: list[str], *, stage: str) -> tuple[int, float, str]:
    t0 = time.monotonic()
    proc = subprocess.run(cmd, capture_output=True, text=True)
    took = time.monotonic() - t0
    tail = "\n".join((proc.stdout or "").strip().splitlines()[-3:])
    status = "OK" if proc.returncode == 0 else f"RC={proc.returncode}"
    print(f"[{stage}] {status} {took:.1f}s  {tail}")
    if proc.returncode != 0:
        err = "\n".join((proc.stderr or "").strip().splitlines()[-5:])
        print(f"[{stage}] stderr: {err}")
    return proc.returncode, took, tail


def _watchlist() -> tuple[list[str], int]:
    import json
    cfg = json.loads(WATCHLIST.read_text(encoding="utf-8"))
    return cfg["symbols"], int(cfg.get("report_window_days", 7))


def stage_cmd(stage: str) -> list[str]:
    """步骤名 → 命令行。窗口与观察池集中在这里，改口径只动本文件与 watchlist。"""
    if stage == "calendar":
        return [PY, str(HERE / "collect_backup_calendar.py")]
    if stage == "csi_index":
        return [PY, str(HERE / "collect_backup_csi_index.py")]
    if stage == "equity":
        # 采集与提升分两条命令，由 run_stage 顺序执行
        return [PY, str(HERE / "collect_backup_market.py")]
    if stage == "crossasset":
        return [PY, str(HERE / "collect_backup_crossasset.py")]
    if stage == "macro":
        return [PY, str(HERE / "collect_backup_macro.py"), "--promote"]
    if stage == "news":
        return [PY, str(HERE / "collect_backup_news.py"), "--promote"]
    if stage == "proxy":
        symbols, _ = _watchlist()
        return [PY, str(HERE / "collect_backup_sentiment_proxy.py"),
                "--symbols", *symbols]
    if stage == "reports":
        symbols, window = _watchlist()
        end = date.today()
        begin = end - timedelta(days=window)
        return [PY, str(HERE / "collect_backup_reports.py"),
                "--symbols", *symbols,
                "--begin", begin.isoformat(), "--end", end.isoformat(),
                "--promote"]
    raise KeyError(stage)


def run_stage(stage: str) -> int:
    """执行单个步骤。equity 步骤额外追一次白名单提升。

    equity 的 rc=1 语义是「有标的全源失败（批次 PARTIAL）」，其中停牌股
    两源 0 行是已知良性情形（docs/17：如实留空不造数），无人值守下不应
    每天报失败。启发式：失败标的数 ≤ max(2, 总数×1%) 时降级为 WARN，
    只记日志不算轮次失败；系统性故障（大面积失败）仍按失败告警。
    """
    if stage == "equity":
        import re
        cmd = stage_cmd(stage)
        t0 = time.monotonic()
        proc = subprocess.run(cmd, capture_output=True, text=True)
        took = time.monotonic() - t0
        rc = proc.returncode
        m_todo = re.search(r"(\d+)/(\d+) 个标的共 (\d+) 行待补", proc.stdout or "")
        m_fail = re.search(r"全源失败 (\d+)", proc.stdout or "")
        benign = False
        if rc == 1 and m_todo and m_fail:
            todo, total = int(m_todo.group(1)), int(m_todo.group(2))
            failed = int(m_fail.group(1))
            benign = failed <= max(2, total // 100)
            if benign:
                print(f"[equity] WARN {took:.1f}s  "
                      f"{failed}/{todo} 个标的全源失败（疑似停牌，批次已记 PARTIAL，"
                      f"如实留空不造数）")
        if not (rc == 1 and benign):
            tail = "\n".join((proc.stdout or "").strip().splitlines()[-3:])
            print(f"[equity] {'OK' if rc == 0 else f'RC={rc}'} {took:.1f}s  {tail}")
            if rc != 0:
                err = "\n".join((proc.stderr or "").strip().splitlines()[-5:])
                print(f"[equity] stderr: {err}")
        if rc == 0:
            rc2, _, _ = _run(
                [PY, str(HERE / "promote_backup.py"), "--yes"], stage="promote")
            rc = rc2 or rc
        elif benign:
            # 停牌股 0 行写入，但当日可能有其他标的此前未提升的行，仍跑一次白名单
            rc2, _, _ = _run(
                [PY, str(HERE / "promote_backup.py"), "--yes"], stage="promote")
        return 0 if (rc == 0 or benign) else rc
    rc, _, _ = _run(stage_cmd(stage), stage=stage)
    return rc


def main() -> int:
    ap = argparse.ArgumentParser(description="备源链路自动调度（P1~P3 编排入口）")
    ap.add_argument("--once", action="store_true", help="跑一轮全部步骤")
    ap.add_argument("--only", help="只跑单个步骤（calendar/equity/crossasset/"
                    "macro/news/proxy/reports）")
    ap.add_argument("--list", action="store_true", help="列出步骤后退出")
    args = ap.parse_args()

    if args.list:
        for name, desc, writes in STAGES:
            flag = "写主表" if writes else "仅影子"
            print(f"{name:12s} {flag}  {desc}")
        return 0

    if args.only:
        if args.only not in {s[0] for s in STAGES}:
            print(f"[refuse] 未知步骤 {args.only}")
            return 2
        return run_stage(args.only)

    if not args.once:
        ap.print_help()
        return 1

    print(f"[runner] 备源自动轮次开始 {date.today():%Y-%m-%d}")
    print("[runner] 前置检查：合规研报步骤需要 ANALYST_PASSWORD 与 "
          "compliance-svc（8004）/feature-svc（8002）在运行")
    failures: list[str] = []
    t0 = time.monotonic()
    for name, _, _ in STAGES:
        if run_stage(name) != 0:
            failures.append(name)
    took = time.monotonic() - t0
    verdict = "全部成功" if not failures else f"失败步骤: {','.join(failures)}"
    print(f"[runner] 轮次结束，共 {took:.0f}s，{verdict}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())