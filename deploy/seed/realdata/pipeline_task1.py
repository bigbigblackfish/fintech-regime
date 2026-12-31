#!/usr/bin/env python3
"""任务一 · 数据处理流水线：MCP 落盘 → ETL → 灌库 → 质量探针 → 水位同步。"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "packages" / "core"))
sys.path.insert(0, str(HERE))

from update_orchestrator import ENV, ch, mysql, new_batch, close_batch, record_item  # noqa: E402

sys.path.insert(0, str(ROOT / "packages"))
from core.crossasset_targets import default_history_start  # noqa: E402
from core.ingestion_gap import session_close  # noqa: E402

CROSS_WM_DATASET = "ods.market_bar"
CROSS_WM_TARGET = "BOND;COMMODITY;FX"
UNIVERSE_WM_TARGET = "HS300;STAR50"


def _py() -> str:
    # 容器（Linux）里不能用宿主机 macOS 的 .venv-test——仓库整体 bind mount
    # 进容器后该路径可见但二进制不可执行（exec format error），必须走解释器自身。
    if sys.platform.startswith("linux"):
        return sys.executable
    venv = ROOT / ".venv-test" / "bin" / "python"
    return str(venv if venv.exists() else Path(sys.executable))


def _in_linux_container() -> bool:
    return sys.platform.startswith("linux") and Path("/.dockerenv").exists()


_progress_cb = None


def _progress(text: str) -> None:
    cb = _progress_cb
    if not cb or not text:
        return
    try:
        cb(text[:500])
    except Exception:
        return


def run_cmd(cmd: list[str], *, cwd: Path | None = None) -> None:
    proc = subprocess.Popen(
        cmd, cwd=cwd or HERE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    chunks: list[str] = []
    assert proc.stdout is not None
    for line in proc.stdout:
        chunks.append(line)
        text = line.strip()
        if text:
            _progress(text)
    code = proc.wait()
    if code != 0:
        tail = "".join(chunks)[-2000:]
        raise RuntimeError(f"命令失败 {' '.join(cmd[:3])}... : {tail}")


def sync_watermarks() -> None:
    """从真实库刷新 ingestion_watermark（与 06b 种子逻辑一致）。

    禁止 ``ods.market_bar FINAL`` 全表扫（750 万+ 行易 Code 241）。
    水位用 max/count 即可，Replacing 重复行不影响 max(trade_date)。
    """
    _wm = "SETTINGS max_memory_usage = 250000000, max_threads = 1"
    stmts = [
        ("ods.market_bar", "ALL",
         "SELECT max(trade_date), count() FROM ods.market_bar "
         f"WHERE is_real=1 AND NOT startsWith(symbol, 'LITE:') {_wm}"),
        ("ods.macro_indicator", "ALL",
         f"SELECT max(period_end), count() FROM ods.macro_indicator {_wm}"),
        ("dws.daily_features", "real-feat-v1",
         "SELECT max(trade_date), count() FROM dws.daily_features "
         f"WHERE feature_version='real-feat-v1' {_wm}"),
    ]
    for ds, target, q in stmts:
        parts = ch(q).split("\t")
        if len(parts) < 2:
            continue
        dmax, cnt = parts[0], parts[1]
        mysql(
            "REPLACE INTO ingestion_watermark "
            "(dataset, target, last_period_end, last_run_at, row_count, status, note) "
            f"VALUES ('{ds}', '{target}', '{dmax}', NOW(), {cnt}, 'OK', 'pipeline_task1 自动同步')"
        )
    for ds, col in (("ods_news", "available_at"),):
        row = mysql(f"SELECT DATE(max({col})), COUNT(*) FROM {ds}", True).strip()
        if row:
            p = row.split("\t")
            mysql(
                "REPLACE INTO ingestion_watermark "
                "(dataset, target, last_period_end, last_run_at, row_count, status, note) "
                f"VALUES ('{ds}', 'ALL', '{p[0]}', NOW(), {p[1]}, 'OK', 'pipeline_task1 自动同步')"
            )
    ff = mysql("SELECT max(trade_date), COUNT(*) FROM ods_fund_flow_daily", True).strip()
    if ff:
        p = ff.split("\t")
        mysql(
            "REPLACE INTO ingestion_watermark "
            "(dataset, target, last_period_end, last_run_at, row_count, status, note) "
            f"VALUES ('ods_fund_flow_daily', 'ALL', '{p[0]}', NOW(), {p[1]}, 'OK', 'pipeline_task1 自动同步')"
        )
    cross = ch(
        "SELECT count() FROM ("
        "SELECT symbol, trade_date FROM ods.market_bar "
        "WHERE asset_type IN ('BOND','COMMODITY','FX') "
        "AND is_real=1 AND NOT startsWith(symbol, 'LITE:') "
        "GROUP BY symbol, trade_date"
        f") {_wm}"
    )
    if cross and int(cross) > 0:
        # 各序列截止日期不一致。水位取其中最早的那个，
        # 下次增量才会补上较短的债券、汇率，而不是被更长的黄金序列跳过。
        mx = ch(
            "SELECT toString(min(latest)) FROM ("
            "SELECT max(trade_date) AS latest FROM ods.market_bar "
            "WHERE asset_type IN ('BOND','COMMODITY','FX') AND is_real=1 "
            "AND NOT startsWith(symbol, 'LITE:') "
            f"GROUP BY symbol) {_wm}"
        )
        mysql(
            "REPLACE INTO ingestion_watermark "
            "(dataset, target, last_period_end, last_run_at, row_count, status, note) "
            f"VALUES ('ods.market_bar', 'BOND;COMMODITY;FX', '{mx}', NOW(), {cross}, 'OK', '跨资产 MCP 已入库')"
        )
    equity = ch(
        "SELECT toString(max(trade_date)), count() FROM ods.market_bar "
        f"WHERE is_real=1 AND asset_type='EQUITY' {_wm}"
    )
    parts = (equity or "").split("\t")
    if len(parts) >= 2 and parts[0] and parts[0] != "\\N" and int(parts[1] or 0) > 0:
        mysql(
            "REPLACE INTO ingestion_watermark "
            "(dataset, target, last_period_end, last_run_at, row_count, status, note) "
            f"VALUES ('ods.market_bar', '{UNIVERSE_WM_TARGET}', '{parts[0]}', NOW(), {parts[1]}, 'OK', "
            "'沪深300与科创50成分并集的股票水位')"
        )
    lite = ch(
        "SELECT toString(max(trade_date)), count() FROM ods.market_bar "
        f"WHERE is_real=1 AND startsWith(symbol, 'LITE:') {_wm}"
    )
    lite_parts = (lite or "").split("\t")
    if len(lite_parts) >= 2 and lite_parts[0] and lite_parts[0] not in ("\\N", "None") and int(float(lite_parts[1] or 0)) > 0:
        mysql(
            "REPLACE INTO ingestion_watermark "
            "(dataset, target, last_period_end, last_run_at, row_count, status, note) "
            f"VALUES ('ods.market_bar', 'LITE', '{lite_parts[0][:10]}', NOW(), {int(float(lite_parts[1]))}, 'OK', "
            "'一屏公开序列，不计入主链 ALL 水位')"
        )


def incremental_range(
    dataset: str, *, target: str | None = None, end: date | None = None,
) -> tuple[date | None, date, date] | None:
    if target:
        row = mysql(
            "SELECT IFNULL(DATE_FORMAT(last_period_end,'%Y-%m-%d'),'NONE'), status "
            f"FROM ingestion_watermark WHERE dataset='{dataset}' AND target='{target}' LIMIT 1",
            True,
        ).strip()
    else:
        row = mysql(
            f"SELECT IFNULL(DATE_FORMAT(last_period_end,'%Y-%m-%d'),'NONE'), status "
            f"FROM ingestion_watermark WHERE dataset='{dataset}' ORDER BY (status='OK') DESC LIMIT 1",
            True,
        ).strip()
    if not row:
        return None
    p = row.split("\t")
    wm, st = p[0], p[1]
    # 有具体水位日就从次日增量。STALE 表示落后，仍从该日往后补，不改成全历史重拉。
    if wm in {"", "NONE", "None"} or st == "EMPTY_BY_DESIGN":
        return None
    start = date.fromisoformat(wm) + timedelta(days=1)
    end = end or date.today()
    if start > end:
        return None
    return date.fromisoformat(wm), start, end


def crossasset_collect_window(*, full_backfill: bool = False) -> tuple[str, str]:
    """固定目标跨资产：按 BOND;COMMODITY;FX 水位增量，否则从历史起点全量拉取。"""
    if full_backfill:
        return default_history_start(), date.today().isoformat()
    rng = incremental_range(CROSS_WM_DATASET, target=CROSS_WM_TARGET)
    if rng:
        _, lo, hi = rng
        return lo.isoformat(), hi.isoformat()
    return default_history_start(), date.today().isoformat()


def cn_closed_day(now: datetime | None = None) -> date:
    """A 股最近一个已收盘日。16:00 前不含当天。"""
    local = (now or datetime.now(ZoneInfo("Asia/Shanghai"))).astimezone(ZoneInfo("Asia/Shanghai"))
    return session_close(local.date(), local.hour * 60 + local.minute, "cn")


def universe_collect_window() -> tuple[str | None, str]:
    """有成分水位时只拉水位次日到最近收盘日。lo 为 CURRENT 表示无需取数。"""
    end = cn_closed_day()
    rng = incremental_range(CROSS_WM_DATASET, target=UNIVERSE_WM_TARGET, end=end)
    if rng:
        _, lo, hi = rng
        return lo.isoformat(), hi.isoformat()
    row = mysql(
        "SELECT IFNULL(DATE_FORMAT(last_period_end,'%Y-%m-%d'),'NONE'), status "
        f"FROM ingestion_watermark WHERE dataset='{CROSS_WM_DATASET}' "
        f"AND target='{UNIVERSE_WM_TARGET}' LIMIT 1",
        True,
    ).strip()
    if row:
        wm, st = (row.split("\t") + ["", ""])[:2]
        if wm not in {"", "NONE", "None"} and st != "EMPTY_BY_DESIGN":
            if date.fromisoformat(wm[:10]) >= end:
                return "CURRENT", end.isoformat()
    return None, end.isoformat()


def stage_mcp_universe(incremental_start: str | None, end: str) -> None:
    cmd = [_py(), str(HERE / "collect_mcp_universe.py"), "--fetch", "--end", end]
    if incremental_start:
        cmd.extend(["--incremental-start", incremental_start])
    run_cmd(cmd)


def _coverage_rows(closed: date) -> dict[str, dict]:
    from core.base_catalog import coverage_count_sql

    text = ch(coverage_count_sql(closed, tsv=True))
    rows: dict[str, dict] = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        # asset, active_total, current, inactive, latest
        asset, symbols, current, inactive, latest = (parts + [""] * 5)[:5]
        rows[asset] = {
            "total": int(float(symbols or 0)),
            "current": int(float(current or 0)),
            "inactive": int(float(inactive or 0)),
            "latest": (latest or "")[:10],
        }
    return rows


def _coverage_text(closed: date) -> str:
    from core.base_catalog import format_coverage_report

    return format_coverage_report(_coverage_rows(closed), closed)


def _warehouse_emit_after(closed: date) -> str:
    """只把活跃跟踪池内落后的代码纳入变换起点，避免退市股把全表回放到数年。"""
    from core.base_catalog import warehouse_lag_start_sql

    raw = ch(warehouse_lag_start_sql(closed)).strip()[:10]
    if len(raw) == 10 and raw[0].isdigit():
        return raw
    return (closed - timedelta(days=40)).isoformat()


def stage_mcp_warehouse(end: str) -> None:
    run_cmd([
        _py(), str(HERE / "collect_mcp_universe.py"),
        "--warehouse", "--end", end,
    ])


def _newest_warehouse_csv() -> float:
    quotes = HERE / "raw" / "quotes"
    newest = 0.0
    if not quotes.is_dir():
        return newest
    for path in quotes.glob("univ_*warehouse*.csv"):
        newest = max(newest, path.stat().st_mtime)
    return newest


def _warehouse_needs_load(saved: int) -> bool:
    """本轮新写入，或上次入库没吃完已落盘的文件，都要再变换。已铺满的批次不重取。"""
    newest = _newest_warehouse_csv()
    if saved > 0:
        return True
    if newest <= 0:
        return False
    mark = HERE / "raw" / "warehouse_etl_mark"
    if not mark.is_file():
        return True
    try:
        return newest > float(mark.read_text(encoding="utf-8").strip())
    except ValueError:
        return True


def _mark_warehouse_loaded() -> None:
    newest = _newest_warehouse_csv()
    if newest <= 0:
        return
    mark = HERE / "raw" / "warehouse_etl_mark"
    mark.parent.mkdir(parents=True, exist_ok=True)
    mark.write_text(str(newest), encoding="utf-8")


def stage_mcp_crossasset(start: str, end: str, *, merge: bool = True) -> int:
    cmd = [_py(), str(HERE / "collect_mcp_crossasset.py"), "--start", start, "--end", end]
    if merge:
        cmd.append("--merge")
    else:
        cmd.append("--no-merge")
    run_cmd(cmd)
    return 0


def stage_load_crossasset() -> None:
    """只把已校验的跨资产 CSV 写入 ods.market_bar，不重灌股票与指数分区。"""
    run_cmd([_py(), str(HERE / "load_crossasset_bars.py")])


def stage_etl(*, full: bool = False, emit_after: str | None = None) -> None:
    """full=True 走本机全量 etl_transform；否则走调度专用增量脚本。"""
    if full:
        run_cmd([_py(), str(HERE / "etl_transform.py")])
        return
    cmd = [_py(), str(HERE / "etl_transform_incremental.py")]
    if emit_after:
        cmd.extend(["--emit-after", emit_after])
    run_cmd(cmd)


def stage_load(*, full: bool = False) -> None:
    if full:
        run_cmd(["bash", str(HERE / "load_real_data.sh")])
    else:
        run_cmd(["bash", str(HERE / "load_real_data_incremental.sh")])


def stage_refresh_dwd() -> None:
    run_cmd([_py(), str(HERE / "refresh_dwd.py")])


def stage_quality() -> None:
    run_cmd([_py(), str(HERE / "quality_probes.py")])
    run_cmd(["bash", str(HERE / "load_quality_probes.sh")])


def stage_equity_model() -> None:
    """股票行情入库后，把 HMM 和规则基线补到当前行情截止日。"""
    _progress("正在用最新行情计算股票状态")
    run_cmd([_py(), str(HERE / "refresh_equity_state.py")])


def stage_changepoint() -> None:
    """股票行情入库后，用冻结惩罚项把 PELT 变点分段补到指数收益截止日。"""
    _progress("正在用最新指数收益补变点分段")
    run_cmd([_py(), str(HERE / "refresh_changepoint.py")])


def stage_cross_model() -> None:
    """跨资产四条序列入库后，用冻结参数解码联合 HMM 的新共同日。"""
    _progress("正在解码跨资产联合状态")
    run_cmd([_py(), str(HERE / "refresh_cross_hmm.py")])


def stage_factor_scores() -> None:
    """日频特征已经写入后，把等权横截面打分补到特征截止日。"""
    _progress("正在用最新日频特征补横截面打分")
    run_cmd([_py(), str(HERE / "refresh_factor_scores.py")])


def _reject_full_in_worker() -> None:
    """全量重建峰值远超 worker 512m；默认禁止在容器内跑，本机手工除外。"""
    if not _in_linux_container():
        return
    if os.environ.get("REGIME_ALLOW_FULL_IN_WORKER") == "1":
        return
    raise RuntimeError(
        "FULL 全量重建禁止在 ingestion-worker 内执行（整机 512m 预算）。"
        "请本机运行 etl_transform.py + load_real_data.sh，"
        "或显式设置 REGIME_ALLOW_FULL_IN_WORKER=1。"
    )


def run_pipeline(
    pipeline: str,
    *,
    operator: str = "runner",
    trigger: str = "manual",
    schedule_id: str | None = None,
    progress=None,
) -> tuple[str, str]:
    """返回 (batch_id, message)。progress 在执行中收到当前步骤，供页面显示。"""
    global _progress_cb
    mode = "INCREMENTAL" if pipeline != "FULL" else "FULL"
    bid = new_batch(mode if pipeline != "QUALITY" else "DRY_RUN", operator, trigger)
    msg_parts: list[str] = []
    try:
        _progress_cb = progress
        if pipeline == "FULL":
            _reject_full_in_worker()

        if pipeline == "DAILY_REPORT":
            _progress("正在生成任务一和任务二日报")
            run_cmd([_py(), str(HERE / "write_daily_report.py")])
            msg_parts.append("daily_report")
            record_item(bid, "reports.daily", "ALL", status="OK", message="daily_report")
            close_batch(bid, "SUCCEEDED", message="daily_report")
            return bid, "daily_report"

        if pipeline in ("MCP_CROSSASSET", "MCP_CROSSASSET_BACKFILL"):
            full = pipeline == "MCP_CROSSASSET_BACKFILL"
            lo, hi = crossasset_collect_window(full_backfill=full)
            stage_mcp_crossasset(lo, hi, merge=True)
            stage_load_crossasset()
            try:
                stage_cross_model()
                msg_parts.append("cross_model")
            except Exception as exc:  # noqa: BLE001
                msg_parts.append(f"联合模型未完成: {exc}"[:500])
            msg_parts.append(
                f"MCP crossasset {'backfill' if full else 'incremental'} {lo}~{hi} load_crossasset_bars"
            )

        if pipeline == "MCP_UNSTRUCT":
            run_cmd([_py(), str(HERE / "collect_mcp_unstruct.py")])
            msg_parts.append("mcp_unstruct")

        universe_current = False
        universe_loaded = False
        if pipeline == "MCP_UNIVERSE":
            from core.base_catalog import coverage_is_complete

            end = cn_closed_day()
            before = _coverage_rows(end)
            if coverage_is_complete(before):
                universe_current = True
                msg_parts.append(_coverage_text(end) + "。当日行情尚未形成，未发起取数")
            else:
                # 收盘日已切到「今天」但库内尚无任一只到今天：多为源端日K尚未齐，
                # 不是把退市股算进未完成；分母只用活跃跟踪池（见 base_catalog）。
                eq = before.get("EQUITY") or {}
                if int(eq.get("current") or 0) == 0 and int(eq.get("total") or 0) > 0:
                    msg_parts.append(
                        f"收盘日已为 {end.isoformat()}，活跃池暂无任一只到该日"
                        "（源端日K可能尚未返回），按活跃池补齐、退市/停更不纳入"
                    )
                _progress("正在按库内活跃池补齐股票与指数。" + _coverage_text(end))
                stage_mcp_warehouse(end.isoformat())
                report_path = HERE / "raw" / "warehouse_report.json"
                saved = 0
                if report_path.is_file():
                    saved = int(
                        json.loads(report_path.read_text(encoding="utf-8-sig")).get("saved") or 0
                    )
                if _warehouse_needs_load(saved):
                    _progress("正在增量变换")
                    stage_etl(full=False, emit_after=_warehouse_emit_after(end))
                    _progress("正在写入行情库")
                    stage_load(full=False)
                    _mark_warehouse_loaded()
                    universe_loaded = True
                else:
                    msg_parts.append("本轮无新入库文件，跳过变换/灌库与 DWD 全量刷新")
                msg_parts.append(_coverage_text(end))

        if pipeline == "MCP_SW_INDEX":
            run_cmd([_py(), str(HERE / "collect_mcp_sw_indices.py"), "--discover", "--fetch"])
            stage_etl(full=False)
            stage_load(full=False)
            msg_parts.append("sw industry indices discover+fetch")

        if pipeline == "MCP_MACRO":
            # 宏观主链：JY → Wind → MX 按序降级，写入 MySQL ods_macro_indicator + CH。
            _progress("正在按 MCP 链采集宏观指标（JY→Wind→MX）")
            run_cmd([_py(), str(HERE / "collect_mcp_macro.py")])
            try:
                from refresh_dwd import refresh_macro

                _progress("正在刷新宏观明细层")
                refresh_macro()
                msg_parts.append("collect_mcp_macro + refresh_macro")
            except Exception as exc:  # noqa: BLE001
                msg_parts.append(f"collect_mcp_macro（refresh_macro 跳过: {exc}）")

        if pipeline == "BACKUP_DAILY":
            # 备链路每日补缺：backup_runner 七步编排（calendar/equity/crossasset/
            # macro/news/proxy/reports），影子表 + 白名单提升，主链已有行零变化。
            # 各阶段自行记 ingestion_batch（operator=backup-runner），本批次为外壳。
            run_cmd([_py(), str(ROOT / "deploy" / "seed" / "backup" / "backup_runner.py"), "--once"])
            msg_parts.append("backup_runner --once 七步编排（各阶段批次另记）")

        if pipeline == "LITE_BOARD":
            # 一屏公开序列增量。脚本内跳过已有日期，未收盘不写当日沪深300。
            run_cmd([_py(), str(ROOT / "deploy" / "seed" / "backup" / "collect_lite_board.py")])
            msg_parts.append("collect_lite_board 增量")

        if pipeline == "MCP_FUND_FLOW":
            # 只补已跟踪代码。不扫行情库，也不把资金流失败转去备链路。
            _progress("正在按已跟踪代码增量拉取个股资金流")
            run_cmd([_py(), str(HERE / "collect_mcp_fund_flow.py")])
            msg_parts.append("collect_mcp_fund_flow")

        if pipeline == "MCP_HEALTH":
            # MCP 链路健康检查（docs/35）：initialize 握手探测，每周节流。
            # 探测失败是被观测对象的故障，不是本作业失败——mcp_health_probe 始终退出 0。
            run_cmd([_py(), str(HERE / "mcp_health_probe.py"), "--once"])
            msg_parts.append("mcp_health_probe --once 每周节流探测")

        if pipeline in ("INCREMENTAL", "ETL_LOAD"):
            stage_etl(full=False)
            msg_parts.append("etl_transform_incremental")
            stage_load(full=False)
            msg_parts.append("load_real_data_incremental")

        if pipeline == "FULL":
            stage_etl(full=True)
            msg_parts.append("etl_transform")
            stage_load(full=True)
            msg_parts.append("load_real_data")

        if not universe_current and pipeline in (
            "INCREMENTAL", "FULL", "QUALITY", "ETL_LOAD", "MCP_CROSSASSET", "MCP_CROSSASSET_BACKFILL",
            "MCP_UNIVERSE", "MCP_SW_INDEX",
        ):
            # MCP_UNIVERSE 若本轮没有新 CSV 入库，ods 未变，不必再跑 FINAL/全月重建式刷新
            #（750 万行贴源在 1GB 进程顶下易 Code 241）。有入库或其它 pipeline 仍刷新。
            skip_heavy = pipeline == "MCP_UNIVERSE" and not universe_loaded
            if skip_heavy:
                msg_parts.append("跳过 refresh_dwd/quality（无新行情写入）")
            else:
                _progress("正在刷新日线并做质量检查")
                if pipeline not in ("MCP_CROSSASSET", "MCP_CROSSASSET_BACKFILL"):
                    stage_refresh_dwd()
                stage_quality()
                msg_parts.append("quality_probes")

        if not universe_current and pipeline in (
            "INCREMENTAL", "FULL", "WATERMARK_SYNC", "ETL_LOAD", "QUALITY",
            "MCP_CROSSASSET", "MCP_CROSSASSET_BACKFILL", "MCP_UNIVERSE", "MCP_SW_INDEX",
            "MCP_MACRO", "BACKUP_DAILY",
        ):
            sync_watermarks()
            msg_parts.append("watermark_sync")

        if pipeline in ("INCREMENTAL", "FULL", "ETL_LOAD", "MCP_UNIVERSE", "MCP_SW_INDEX"):
            try:
                stage_equity_model()
                msg_parts.append("equity_model")
            except Exception as exc:
                msg_parts.append(f"股票模型未完成: {exc}"[:500])
            try:
                stage_factor_scores()
                msg_parts.append("factor_scores")
            except Exception as exc:
                msg_parts.append(f"横截面打分未完成: {exc}"[:500])
            try:
                stage_changepoint()
                msg_parts.append("changepoint")
            except Exception as exc:
                msg_parts.append(f"变点分段未完成: {exc}"[:500])

        if pipeline == "MCP_UNSTRUCT":
            touched = ("ods_news", "ods_document")
        elif pipeline == "MCP_MACRO":
            touched = ("ods.macro_indicator",)
        elif pipeline == "BACKUP_DAILY":
            touched = ("ods.market_bar", "ods_news", "ods_document", "ods.macro_indicator")
        elif pipeline == "LITE_BOARD":
            touched = ("ods.market_bar", "ods_index_valuation_daily")
        elif pipeline == "MCP_FUND_FLOW":
            touched = ("ods_fund_flow_daily",)
        elif pipeline == "MCP_HEALTH":
            touched = ("mcp_health_probe",)
        else:
            touched = ("ods.market_bar", "ods.macro_indicator", "dws.daily_features")
        for ds in touched:
            record_item(bid, ds, "ALL", status="OK", message="; ".join(msg_parts))
        close_batch(bid, "SUCCEEDED", message=" | ".join(msg_parts))
        return bid, " | ".join(msg_parts)
    except Exception as e:
        close_batch(bid, "FAILED", message=str(e)[:2000])
        raise
    finally:
        _progress_cb = None


def main() -> int:
    ap = argparse.ArgumentParser(description="任务一数据处理流水线")
    ap.add_argument(
        "pipeline",
        choices=[
            "INCREMENTAL", "FULL", "MCP_CROSSASSET", "MCP_CROSSASSET_BACKFILL", "MCP_UNSTRUCT",
            "MCP_UNIVERSE", "MCP_SW_INDEX", "MCP_MACRO", "ETL_LOAD", "QUALITY", "WATERMARK_SYNC",
            "BACKUP_DAILY", "LITE_BOARD", "MCP_FUND_FLOW", "DAILY_REPORT",
        ],
    )
    ap.add_argument("--operator", default="cli")
    ap.add_argument("--trigger", default="manual")
    args = ap.parse_args()
    bid, msg = run_pipeline(args.pipeline, operator=args.operator, trigger=args.trigger)
    print(f"OK batch={bid} {msg}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
