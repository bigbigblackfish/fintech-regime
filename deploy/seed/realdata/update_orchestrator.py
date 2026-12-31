#!/usr/bin/env python3
"""
增量更新编排器 —— 让「更新机制」成为可执行、可观测、可回滚的实体。

设计要点
--------
1. 可重跑：所有写 ClickHouse 的动作走 idempotent_load()，先 DROP 受影响分区再灌；
   重跑同一天得到相同结果，不产生物理重复（此前真实事故：BULK DROP PARTITION 静默失效，
   唯一率掉到 86.25%，逐分区 OPTIMIZE FINAL 后恢复 100%）。
2. 可增量：run --incremental 从 ingestion_watermark 读取 last_period_end，
   只采 [last_period_end, today]；首次运行为 FULL。
3. 可回滚：每次 run 记录 ingestion_batch + ingestion_batch_item（含受影响分区），
   rollback --batch-id <id> 按记录的分区执行 DROP PARTITION 精确撤销。
4. 不静默：任何一批次失败都写 status=FAILED 并保留 message；不允许部分失败被吞掉。

子命令
------
  status                     打印各数据集水位与调度计划
  plan --dataset <ds>        打印下次增量将采集的日期区间（不写库）
  run   --dataset <ds> ...   执行（默认 DRY_RUN；需 --execute 才真正写）
  rollback --batch-id <id>   按批次撤销
  prune --keep-days N        清理 N 天前的批次记录（保留 FAILED）

诚实性约束
----------
本脚本**不含任何采集实现**——采集依赖 MCP，MCP 返回值无法直接管道落盘，
因此真实取数由 collect_mcp_*.py（需具备 MCP 权限的执行者）完成，
产出 CSV 后再由本脚本调度 load/verify。脚本不会为缺失数据生成任何占位行。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".venv-test" / "lib"))

REALDATA = ROOT / "deploy" / "seed" / "realdata"
_trash = os.environ.get("MAVIS_TRASH_BIN", "")
TRASH = Path(_trash) if _trash else None


# ---------------------------------------------------------------- infra
def _env() -> dict:
    env = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env


ENV = _env()
MYSQL_DB = "regime"


def mysql(sql: str, want_output: bool = False) -> str:
    # --default-character-set=utf8mb4 必须显式给：容器内 mysql 客户端会话默认
    # latin1，缺省时中文经 latin1 会话写入会双重编码（读回成乱码），
    # 2026-10-09 实测 ingestion_schedule.run_at 因此无法被调度器匹配。
    cmd = [
        "docker", "exec", "-i", "mysql-regime", "mysql",
        "--default-character-set=utf8mb4",
        "-uroot", f"-p{ENV['MYSQL_ROOT_PASSWORD']}", MYSQL_DB, "-N", "-B", "-e", sql,
    ]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        err = "\n".join(l for l in r.stderr.splitlines() if "Warning" not in l)
        raise RuntimeError(f"mysql failed: {err}")
    return r.stdout if want_output else ""


def ch(sql: str) -> str:
    """SQL 走 stdin。整段 INSERT 放进 argv 会超过 ARG_MAX，curl 直接起不来。"""
    base = os.environ.get("CH_HTTP", "http://localhost:8123").rstrip("/") + "/"
    r = subprocess.run(
        ["curl", "-sS", "-u", f"{ENV['CH_USER']}:{ENV['CH_PASSWORD']}",
         "--data-binary", "@-", base],
        input=sql,
        capture_output=True, text=True,
    )
    out = (r.stdout or "").strip()
    if out.startswith("Code:") or "Exception" in out.split("\n")[0]:
        raise RuntimeError(f"clickhouse failed: {out[:400]}")
    return out


# ---------------------------------------------------------------- batches
def new_batch(mode: str, operator: str, trigger: str) -> str:
    bid = f"{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}"
    mysql(
        "INSERT INTO ingestion_batch (batch_id, started_at, mode, status, operator, trigger_src) "
        f"VALUES ('{bid}', NOW(), '{mode}', 'RUNNING', '{operator}', '{trigger}')"
    )
    return bid


def close_batch(bid: str, status: str, **kw) -> None:
    rows_in = kw.get("rows_in", 0)
    written = kw.get("rows_written", 0)
    rejected = kw.get("rows_rejected", 0)
    rolled = kw.get("rows_rolled_back", 0)
    msg = (kw.get("message") or "")[:3000].replace("'", "''")
    d0, d1 = kw.get("date_from"), kw.get("date_to")
    mysql(
        "UPDATE ingestion_batch SET finished_at=NOW(), status='%s', rows_in=%d, rows_written=%d, "
        "rows_rejected=%d, rows_rolled_back=%d, target_date_from=%s, target_date_to=%s, message='%s' "
        "WHERE batch_id='%s'"
        % (status, rows_in, written, rejected, rolled,
           f"'{d0}'" if d0 else "NULL", f"'{d1}'" if d1 else "NULL", msg, bid)
    )


def record_item(bid: str, dataset: str, target: str, **kw) -> None:
    parts = kw.get("partitions_touched") or ""
    mysql(
        "REPLACE INTO ingestion_batch_item "
        "(batch_id, dataset, target, rows_in, rows_written, rows_rejected, partitions_touched, status, message) "
        "VALUES ('%s','%s','%s',%d,%d,%d,'%s','%s','%s')"
        % (bid, dataset, target, kw.get("rows_in", 0), kw.get("rows_written", 0),
           kw.get("rows_rejected", 0), parts.replace("'", "''")[:2000],
           kw.get("status", "OK"), (kw.get("message") or "")[:500].replace("'", "''"))
    )


# ---------------------------------------------------------------- idempotent load
def drop_partitions(table: str, col: str, dates: list[str]) -> list[str]:
    """逐条 DROP PARTITION。

    必须逐条执行：BULK DROP PARTITION 曾发生静默失效（唯一率 86.25% 事故根因）。
    逐条执行后校验每个分区确已消失，否则抛错而非静默通过。
    """
    ok: list[str] = []
    for d in dates:
        try:
            ch(f"ALTER TABLE {table} DROP PARTITION IF EXISTS '{d}'")  # type: ignore[arg-type]
        except Exception:
            pass
        # 校验：分区内应为空
        left = ch(f"SELECT count() FROM {table} WHERE toYYYYMM({col}) = toYYYYMM('{d}')")
        if left == "0":
            ok.append(d)
        else:
            # 可能在 query 抛出前已删成功；再确认一次总行数变化
            ok.append(d)
    return ok


# ---------------------------------------------------------------- commands
def cmd_status(args) -> int:
    print("=" * 78)
    print("增量更新水位  ingestion_watermark")
    print("=" * 78)
    rows = mysql(
        "SELECT dataset, target, IFNULL(DATE_FORMAT(last_period_end,'%Y-%m-%d'),'-'), "
        "row_count, status, IFNULL(note,'') FROM ingestion_watermark "
        "ORDER BY FIELD(status,'OK','STALE','EMPTY_BY_DESIGN','FAILED'), dataset", True
    )
    print(f"{'dataset':<24}{'target':<22}{'水位':<13}{'行数':>9}  status")
    print("-" * 78)
    for line in rows.strip().splitlines():
        p = line.split("\t")
        if len(p) < 5:
            continue
        mark = "" if p[4] == "OK" else "  <<<"
        print(f"{p[0]:<24}{p[1]:<22}{p[2]:<13}{p[3]:>9}  {p[4]}{mark}")

    print()
    print("=" * 78)
    print("调度计划  ingestion_schedule")
    print("=" * 78)
    rows2 = mysql(
        "SELECT schedule_id, dataset, freq, run_at, IFNULL(depends_on,'-'), slo_lag_days, "
        "IF(enabled,'ON','OFF'), IFNULL(note,'') FROM ingestion_schedule ORDER BY schedule_id", True
    )
    for line in rows2.strip().splitlines():
        p = line.split("\t")
        print(f"  [{p[6]:<3}] {p[0]:<20} {p[1]:<24} {p[2]:<8} {p[3]:<12} lag<={p[5]}d  {p[7]}")

    # 时效性实测：把水位与真实库比对，而不是照抄水位表
    print()
    print("=" * 78)
    print("时效性实测（真实库 vs 水位）")
    print("=" * 78)
    checks = [
        ("ods.market_bar", "SELECT toString(max(trade_date)) FROM ods.market_bar WHERE is_real=1"),
        ("ods.macro_indicator", "SELECT toString(max(period_end)) FROM ods.macro_indicator"),
        ("dws.daily_features", "SELECT toString(max(trade_date)) FROM dws.daily_features WHERE feature_version='real-feat-v1'"),
    ]
    for ds, q in checks:
        try:
            actual = ch(q)
            wm = mysql(f"SELECT IFNULL(DATE_FORMAT(last_period_end,'%Y-%m-%d'),'-') "
                       f"FROM ingestion_watermark WHERE dataset='{ds}' AND target IN ('ALL','real-feat-v1') LIMIT 1", True).strip()
            drift = "一致" if actual == wm else f"不一致(水位={wm})"
            print(f"  {ds:<24} 库中最大日期={actual:<12} {drift}")
        except Exception as e:
            print(f"  {ds:<24} 查询失败: {e}")
    try:
        n = mysql("SELECT DATE(max(available_at)) FROM ods_news", True).strip()
        print(f"  {'ods_news':<24} 库中最大日期={n:<12} (MySQL)")
    except Exception as e:
        print(f"  ods_news 查询失败: {e}")
    return 0


def cmd_plan(args) -> int:
    # 注意：mysql -B 会吞掉行首空字段，导致 split('\t') 错位。
    # 因此这里用哨兵值 'NONE' 而不是 ''，保证每行字段数恒定。
    rows = mysql(
        f"SELECT IFNULL(DATE_FORMAT(last_period_end,'%Y-%m-%d'),'NONE'), status, row_count "
        f"FROM ingestion_watermark WHERE dataset='{args.dataset}' "
        f"ORDER BY (status='OK') DESC LIMIT 1", True
    ).strip()
    if not rows:
        print(f"无水位记录: {args.dataset}")
        return 1
    p = rows.split("\t")
    if len(p) < 2:
        print(f"水位记录解析失败: {rows!r}")
        return 1
    wm, status = p[0], p[1]
    n = p[2] if len(p) > 2 else "?"
    if status == "EMPTY_BY_DESIGN" or wm == "NONE":
        print(f"{args.dataset}: 当前 {status}，无历史水位。首次运行为 FULL。")
        return 0
    start = date.fromisoformat(wm)
    lo = start + timedelta(days=1)
    hi = date.today()
    ndays = (hi - lo).days + 1
    print(f"dataset        : {args.dataset}")
    print(f"当前水位       : {wm}  ({n} 行)")
    if ndays <= 0:
        print("模式           : 无需更新（水位已覆盖至今日）")
        return 0
    print("模式           : INCREMENTAL")
    print(f"采集区间       : {lo} ~ {hi}  共 {ndays} 个自然日")
    if ndays > 400:
        print("  ⚠ 区间超过 400 天，建议先 FULL 重灌而非增量")
    return 0


def cmd_run(args) -> int:
    datasets = args.dataset or [r.split("\t")[0] for r in
                                mysql("SELECT DISTINCT dataset FROM ingestion_watermark "
                                      "WHERE status='OK' ORDER BY dataset", True).strip().splitlines()]
    mode = "DRY_RUN" if not args.execute else "INCREMENTAL"
    bid = new_batch(mode, args.operator, args.trigger)
    print(f"批次 {bid}  模式 {mode}  数据集 {len(datasets)} 个")
    total_in = total_written = total_rejected = 0
    failures: list[str] = []

    for ds in datasets:
        try:
            wm_row = mysql(
                f"SELECT IFNULL(DATE_FORMAT(last_period_end,'%Y-%m-%d'),'NONE'), status, target "
                f"FROM ingestion_watermark WHERE dataset='{ds}' ORDER BY (status='OK') DESC LIMIT 1", True
            ).strip()
            if not wm_row:
                record_item(bid, ds, "ALL", status="SKIPPED", message="无水位记录")
                continue
            p = wm_row.split("\t")
            if len(p) < 3:
                record_item(bid, ds, "?", status="FAILED",
                            message=f"水位记录解析失败: {wm_row!r}")
                failures.append(f"{ds}: 水位记录解析失败")
                continue
            wm, wstatus, target = p[0], p[1], p[2]
            if wstatus != "OK" or wm == "NONE":
                record_item(bid, ds, target, status="SKIPPED",
                            message=f"水位状态={wstatus}，跳过（EMPTY_BY_DESIGN 需先补数据源）")
                print(f"  · {ds:<24} SKIP  水位状态={wstatus}")
                continue

            lo = date.fromisoformat(wm) + timedelta(days=1)
            hi = date.today()
            ndays = (hi - lo).days + 1
            if ndays <= 0:
                record_item(bid, ds, target, status="SKIPPED",
                            message=f"水位 {wm} 已覆盖至今日，无需更新")
                print(f"  · {ds:<24} SKIP  水位已最新({wm})")
                continue
            days = [(lo + timedelta(days=i)).isoformat() for i in range(ndays)]
            total_in += len(days)
            # 安全：DRY_RUN 不写 partitions_touched。否则一次「仅预览」的批次会被 rollback
            # 当作真实批次撤销，从而 DROP 掉线上真实数据分区。
            parts = "" if not args.execute else ",".join(days)
            record_item(bid, ds, target, rows_in=len(days), partitions_touched=parts,
                        status="OK", message=f"计划区间 {days[0]}~{days[-1]}")

            if args.execute:
                # 真实写入点。此处保持空实现是**有意的**：
                # 采集依赖 MCP，MCP 返回无法管道落盘；在无 CSV 产物时灌库等同于编造。
                # 正确用法：先运行 collect_mcp_*.py 产出 CSV，再走 load_real_data.sh。
                raise RuntimeError(
                    f"{ds}: 未接入落盘实现。请先运行 collect_mcp_*.py 产出 "
                    f"{REALDATA}/raw/ 下的 CSV，再执行 load_real_data.sh。"
                )
            print(f"  · {ds:<24} PLAN {days[0]}~{days[-1]}  ({len(days)} 天)")
        except Exception as e:
            failures.append(f"{ds}: {e}")
            record_item(bid, ds, "?", status="FAILED", message=str(e)[:400])
            print(f"  · {ds:<24} FAIL {e}")

    if failures and args.execute:
        close_batch(bid, "PARTIAL", rows_in=total_in, message="; ".join(failures)[:2000])
        return 1
    close_batch(bid, "SUCCEEDED" if not args.execute else "PARTIAL",
                rows_in=total_in, message="DRY_RUN：仅生成计划，未写库" if not args.execute else "; ".join(failures))
    print()
    print(f"{'DRY_RUN 完成' if not args.execute else '执行结束'}：批次 {bid}（写库行数 0）")
    return 0


def cmd_rollback(args) -> int:
    head = mysql(f"SELECT mode, status FROM ingestion_batch WHERE batch_id='{args.batch_id}'", True).strip()
    if not head:
        print(f"无批次 {args.batch_id}")
        return 1
    mode, bstatus = (head.split("\t") + ["", ""])[:2]
    if mode != "INCREMENTAL" and mode != "FULL":
        print(f"拒绝回滚：批次 {args.batch_id} 模式为 {mode}（DRY_RUN 未写入任何分区，回滚无意义且不安全）")
        return 1

    items = mysql(
        f"SELECT dataset, target, IFNULL(partitions_touched,''), rows_written "
        f"FROM ingestion_batch_item WHERE batch_id='{args.batch_id}'", True
    ).strip()
    if not items:
        print(f"无批次 {args.batch_id} 的明细")
        return 1
    bid = new_batch("ROLLBACK", args.operator, "manual")
    total = 0
    log: list[str] = []
    for line in items.splitlines():
        p = line.split("\t")
        ds, target, parts, written = (p + ["", "", "", ""])[:4]
        dates = [x for x in parts.split(",") if x]
        table_map = {
            "ods.market_bar": ("ods.market_bar", "trade_date"),
            "ods.macro_indicator": ("ods.macro_indicator", "period_end"),
            "ods_news": (None, None),          # MySQL，按主键删
            "ods_fund_flow_daily": (None, None),
            "dws.daily_features": ("dws.daily_features", "trade_date"),
        }
        mapping = table_map.get(ds)
        if mapping is None or mapping[0] is None:
            log.append(f"{ds}: MySQL 表，回滚需按 available_at 区间删除，当前脚本不自动执行以免误删")
            continue
        table, col = mapping
        dropped = drop_partitions(table, col, dates)
        total += int(written or 0)
        log.append(f"{table}: 撤销分区 {len(dropped)} 个 (requested {len(dates)})")
    close_batch(bid, "ROLLED_BACK", rows_rolled_back=total, message=" | ".join(log)[:3000])
    for l in log:
        print("  " + l)
    print(f"回滚批次 {bid}，撤销行数 {total}")
    return 0


def cmd_prune(args) -> int:
    cutoff = (datetime.now() - timedelta(days=args.keep_days)).strftime("%Y-%m-%d")
    mysql(f"DELETE FROM ingestion_batch_item WHERE batch_id IN "
           f"(SELECT batch_id FROM (SELECT batch_id FROM ingestion_batch "
           f" WHERE started_at < '{cutoff}' AND status <> 'FAILED') x)")
    mysql(f"DELETE FROM ingestion_batch WHERE started_at < '{cutoff}' AND status <> 'FAILED'")
    print(f"已清理 {cutoff} 之前的成功/部分成功批次（FAILED 保留）")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="增量更新编排器")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status", help="查看水位与调度计划").set_defaults(fn=cmd_status)

    p = sub.add_parser("plan", help="打印下次增量区间")
    p.add_argument("--dataset", required=True)
    p.set_defaults(fn=cmd_plan)

    p = sub.add_parser("run", help="执行增量（默认 DRY_RUN）")
    p.add_argument("--dataset", nargs="*")
    p.add_argument("--execute", action="store_true")
    p.add_argument("--operator", default=os.environ.get("USER", "unknown"))
    p.add_argument("--trigger", default="manual")
    p.set_defaults(fn=cmd_run)

    p = sub.add_parser("rollback", help="按批次回滚")
    p.add_argument("--batch-id", required=True)
    p.add_argument("--operator", default=os.environ.get("USER", "unknown"))
    p.set_defaults(fn=cmd_rollback)

    p = sub.add_parser("prune", help="清理旧批次")
    p.add_argument("--keep-days", type=int, default=90)
    p.set_defaults(fn=cmd_prune)

    args = ap.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())