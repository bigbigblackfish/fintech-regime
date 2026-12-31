"""调度计划：时长预估与同日时钟冲突检测。

ingestion-worker 串行消费队列：两个「每日 HH:MM」计划的时间窗重叠时，后发任务会排队延迟。
「每 30 分钟」类不定时刻计划不参与两两时钟冲突，但会标出与跨整点/半点的日任务风险说明。
"""
from __future__ import annotations

import re
from typing import Any

_HHMM = re.compile(r"^(\d{1,2}):(\d{2})$")

# 无历史样本时的默认预估（秒）。偏保守，便于冲突早发现。
DEFAULT_DURATION_SEC: dict[str, int] = {
    # 2026-12-19 实测：17:30 档近 30 天 avg≈2h（p90 口径 avg×1.25≈2.5h），
    # 12-18 一次 8h19m。无历史的新环境按 2.5h 保守预估，避免低估冲突窗口。
    "sch_market_bar": 150 * 60,
    "sch_macro": 5 * 60,
    "sch_news": 2 * 60,
    "sch_sentiment": 5 * 60,
    "sch_fund_flow": 6 * 60,
    "sch_daily_features": 10 * 60,
    "sch_quality_probe": 6 * 60,
    "sch_crossasset": 10 * 60,
    "sch_unstruct": 12 * 60,
    "sch_regime": 5 * 60,
    "sch_backup_daily": 18 * 60,
    "sch_lite_board_am": 4 * 60,
    "sch_lite_board_pm": 4 * 60,
    # MCP 链路健康检查：3 次 initialize 串行，含超时上限 <60s（docs/35）
    "sch_mcp_health": 60,
}

_MIN_SEC = 60
_MAX_SEC = 3 * 60 * 60


def parse_clock_minutes(run_at: str) -> int | None:
    """解析 HH:MM → 当日分钟数；非时钟表达式返回 None。"""
    text = (run_at or "").strip()
    m = _HHMM.match(text)
    if not m:
        return None
    hh, mm = int(m.group(1)), int(m.group(2))
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        return None
    return hh * 60 + mm


def is_flexible_run_at(run_at: str) -> bool:
    text = (run_at or "").strip()
    return ("分钟" in text) or text.startswith("每") or parse_clock_minutes(text) is None


def format_duration(sec: int) -> str:
    sec = max(0, int(sec))
    if sec < 60:
        return f"{sec} 秒"
    if sec < 3600:
        m, s = divmod(sec, 60)
        return f"{m} 分" if s == 0 else f"{m} 分 {s} 秒"
    h, rem = divmod(sec, 3600)
    m = rem // 60
    return f"{h} 小时" if m == 0 else f"{h} 小时 {m} 分"


def default_duration_sec(schedule_id: str) -> int:
    return int(DEFAULT_DURATION_SEC.get(schedule_id, 8 * 60))


def duration_from_history(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """rows: schedule_id, avg_sec, p90_sec, samples（由 SQL 聚合）。"""
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        sid = str(row.get("schedule_id") or "")
        if not sid:
            continue
        samples = int(row.get("samples") or 0)
        avg = float(row.get("avg_sec") or 0)
        p90 = float(row.get("p90_sec") or avg)
        # 取 p90 与默认的较大者再封顶，避免偶发短跑低估冲突。
        est = int(max(p90, default_duration_sec(sid) * 0.5, _MIN_SEC))
        est = min(est, _MAX_SEC)
        out[sid] = {
            "estimated_sec": est,
            "estimated_label": format_duration(est),
            "source": "history" if samples >= 3 else "default+history",
            "samples": samples,
            "avg_sec": int(avg) if samples else None,
            "p90_sec": int(p90) if samples else None,
        }
    return out


def estimate_for_schedules(
    schedules: list[dict[str, Any]],
    history: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    hist = history or {}
    enriched: list[dict[str, Any]] = []
    for sch in schedules:
        sid = str(sch.get("schedule_id") or "")
        h = hist.get(sid) or {}
        est = int(h.get("estimated_sec") or default_duration_sec(sid))
        est = max(_MIN_SEC, min(est, _MAX_SEC))
        run_at = str(sch.get("run_at") or "")
        start = parse_clock_minutes(run_at)
        item = dict(sch)
        item["estimated_sec"] = est
        item["estimated_label"] = format_duration(est)
        item["duration_source"] = h.get("source") or "default"
        item["duration_samples"] = int(h.get("samples") or 0)
        item["clock_start_minute"] = start
        item["clock_end_minute"] = (start + (est + 59) // 60) if start is not None else None
        item["flexible"] = is_flexible_run_at(run_at)
        enriched.append(item)
    return enriched


def _intervals_overlap(a0: int, a1: int, b0: int, b1: int) -> bool:
    return a0 < b1 and b0 < a1


def detect_conflicts(schedules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """对已 enrich 的计划做冲突检测。仅比较 enabled 且带 HH:MM 的项。"""
    clock: list[dict[str, Any]] = []
    for sch in schedules:
        if not sch.get("enabled"):
            continue
        start = sch.get("clock_start_minute")
        if start is None:
            continue
        end = sch.get("clock_end_minute")
        if end is None:
            end = start + max(1, (int(sch.get("estimated_sec") or 60) + 59) // 60)
        clock.append({**sch, "clock_start_minute": int(start), "clock_end_minute": int(end)})

    conflicts: list[dict[str, Any]] = []
    for i, a in enumerate(clock):
        for b in clock[i + 1 :]:
            if not _intervals_overlap(
                a["clock_start_minute"], a["clock_end_minute"],
                b["clock_start_minute"], b["clock_end_minute"],
            ):
                continue
            overlaps = max(
                0,
                min(a["clock_end_minute"], b["clock_end_minute"])
                - max(a["clock_start_minute"], b["clock_start_minute"]),
            )
            conflicts.append({
                "a": a["schedule_id"],
                "b": b["schedule_id"],
                "overlap_minutes": overlaps,
                "severity": "hard",
                "message": (
                    f"{a['schedule_id']}（约 {a.get('estimated_label')}）与 "
                    f"{b['schedule_id']}（约 {b.get('estimated_label')}）"
                    f"在同日时间窗重叠约 {overlaps} 分钟；worker 串行，后发任务会排队。"
                ),
            })

    # 软提示：存在不定时刻计划时，只给一条总览（避免与每条日任务两两刷屏）
    flexible = [s for s in schedules if s.get("enabled") and s.get("flexible")]
    if flexible and clock:
        ids = "、".join(str(s["schedule_id"]) for s in flexible)
        conflicts.append({
            "a": flexible[0]["schedule_id"],
            "b": "*",
            "overlap_minutes": None,
            "severity": "soft",
            "message": (
                f"不定时刻计划（{ids}）可能与日频时钟任务交错；"
                "worker 串行，入队时若有日任务在跑会排队延迟。"
            ),
        })

    # depends_on：若依赖的上游结束时刻晚于本任务开始，标 soft
    by_id = {str(s.get("schedule_id")): s for s in schedules}
    for sch in clock:
        dep_raw = str(sch.get("depends_on") or "")
        for tok in re.split(r"[,;|\s]+", dep_raw):
            dep = tok.strip()
            if not dep or dep not in by_id:
                continue
            upstream = by_id[dep]
            if not upstream.get("enabled"):
                continue
            u_start = upstream.get("clock_start_minute")
            u_end = upstream.get("clock_end_minute")
            if u_start is None or u_end is None:
                continue
            if u_end > sch["clock_start_minute"]:
                conflicts.append({
                    "a": dep,
                    "b": sch["schedule_id"],
                    "overlap_minutes": u_end - sch["clock_start_minute"],
                    "severity": "soft",
                    "message": (
                        f"{sch['schedule_id']} 依赖 {dep}，但按预估 "
                        f"{dep} 约到 {u_end // 60:02d}:{u_end % 60:02d} 才结束，"
                        f"晚于 {sch['schedule_id']} 的开始时刻。"
                    ),
                })
    return conflicts


def apply_patch(
    schedules: list[dict[str, Any]],
    schedule_id: str,
    *,
    run_at: str | None = None,
    enabled: bool | None = None,
    note: str | None = None,
) -> list[dict[str, Any]]:
    """返回打补丁后的计划副本（不写库），供预览冲突。"""
    out = []
    for sch in schedules:
        row = dict(sch)
        if row.get("schedule_id") == schedule_id:
            if run_at is not None:
                row["run_at"] = run_at
            if enabled is not None:
                row["enabled"] = 1 if enabled else 0
            if note is not None:
                row["note"] = note
        out.append(row)
    return out


def validate_run_at(run_at: str) -> str:
    text = (run_at or "").strip()
    if not text:
        raise ValueError("run_at 不能为空")
    if len(text) > 16:
        raise ValueError("run_at 过长")
    if parse_clock_minutes(text) is not None:
        hh, mm = text.split(":", 1)
        return f"{int(hh):02d}:{mm[:2]}"
    if is_flexible_run_at(text):
        return text
    raise ValueError("run_at 须为 HH:MM，或「每 30 分钟」类不定时刻表达式")
