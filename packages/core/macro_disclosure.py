"""宏观指标披露周期：统计期 ≠ 日频交易日，月/季须按法定发布节奏判定。

约定（与种子 notes / collect_backup_macro.statutory_release 一致）：
- 日频 D：period_end ≈ release_date，按日频 freshness（默认 3 天）
- 月频 M：次月 10 日披露上月；未到披露日不算落后
- 季频 Q（GDP）：季末次月 20 日披露；未到披露日不算落后
"""
from __future__ import annotations

from calendar import monthrange
from datetime import date
from typing import Any


def _month_end(year: int, month: int) -> date:
    return date(year, month, monthrange(year, month)[1])


def normalize_freq(raw: Any) -> str:
    text = str(raw or "").strip().upper()
    if text in ("D", "日", "DAY", "DAILY"):
        return "D"
    if text in ("W", "周", "WEEK", "WEEKLY"):
        return "W"
    if text in ("M", "月", "MONTH", "MONTHLY"):
        return "M"
    if text in ("Q", "季", "QUARTER", "QUARTERLY"):
        return "Q"
    return text[:1] if text else "?"


def statutory_release_day(period_end: date, freq: str) -> date:
    """给定统计期末，返回法定披露日（日历日）。"""
    f = normalize_freq(freq)
    if f == "D":
        return period_end
    if f == "Q":
        # 季末次月 20 日
        if period_end.month == 12:
            return date(period_end.year + 1, 1, 20)
        return date(period_end.year, period_end.month + 1, 20)
    # 月频（及周频近似）：次月 10 日
    if period_end.month == 12:
        return date(period_end.year + 1, 1, 10)
    return date(period_end.year, period_end.month + 1, 10)


def expected_period_end(asof: date, freq: str) -> date | None:
    """截至 asof，按法定披露节奏「应当」已入库的最新统计期末。"""
    f = normalize_freq(freq)
    if f == "D":
        return asof
    if f == "Q":
        # 从近到远找最后一个披露日已过的季度
        for y in range(asof.year, asof.year - 3, -1):
            for m, day in ((12, 31), (9, 30), (6, 30), (3, 31)):
                pe = date(y, m, day)
                if pe > asof:
                    continue
                if statutory_release_day(pe, "Q") <= asof:
                    return pe
        return None
    # 月频：asof 日 ≥10 → 上月末；否则 → 上上月末
    if asof.day >= 10:
        y, m = asof.year, asof.month - 1
    else:
        y, m = asof.year, asof.month - 2
    if m <= 0:
        y -= 1
        m += 12
    return _month_end(y, m)


def daily_freshness(latest: date | None, asof: date, *, ok_days: int = 3) -> str:
    if latest is None:
        return "无数据"
    lag = (asof - latest).days
    if lag <= ok_days:
        return "已更新"
    return f"落后{lag}天"


def assess_macro_band(
    asof: date,
    freq: str,
    series: list[dict[str, Any]],
    *,
    daily_ok_days: int = 3,
) -> dict[str, Any]:
    """评估同一频率下各指标序列的披露状态。

    series 项至少含：indicator_code, period_end（最新统计期）,
    可选 release_date、stat_source、indicator_name。
    """
    f = normalize_freq(freq)
    label = {"D": "日频", "M": "月频", "Q": "季频", "W": "周频"}.get(f, f)
    rows = int(sum(int(s.get("rows") or 0) for s in series))
    periods = [_as_date(s.get("period_end")) for s in series]
    periods = [p for p in periods if p]
    releases = [_as_date(s.get("release_date")) for s in series]
    releases = [r for r in releases if r]
    earliest_candidates = [_as_date(s.get("earliest")) for s in series]
    earliest_candidates = [e for e in earliest_candidates if e]
    sources = [str(s.get("stat_source") or "") for s in series if s.get("stat_source")]
    primary = max(sources, key=sources.count) if sources else "—"

    if f == "D":
        latest = max(periods) if periods else None
        status = daily_freshness(latest, asof, ok_days=daily_ok_days)
        disclosure = f"日频：统计期≈披露日，滞后阈 {daily_ok_days} 天"
        return {
            "freq": f,
            "freq_label": label,
            "rows": rows,
            "series_count": len(series),
            "earliest": min(earliest_candidates) if earliest_candidates else None,
            "latest": latest,
            "latest_release": max(releases) if releases else latest,
            "primary_source": primary,
            "status": status,
            "disclosure": disclosure,
            "note": disclosure,
            "expected_period": None,
            "ready": len(series),
            "due": len(series),
        }

    expected = expected_period_end(asof, f)
    ready_codes: list[str] = []
    lagging: list[str] = []
    for s in series:
        code = str(s.get("indicator_code") or s.get("indicator_name") or "?")
        pe = _as_date(s.get("period_end"))
        if expected is None or pe is None:
            lagging.append(code)
            continue
        if pe >= expected:
            ready_codes.append(code)
        else:
            lagging.append(code)

    due = len(series)
    ready_n = len(ready_codes)
    latest = max(periods) if periods else None
    latest_release = max(releases) if releases else None
    due_day = statutory_release_day(expected, f) if expected else None

    if due == 0:
        status = "无数据"
    elif ready_n >= due:
        status = f"已更新（{label}）"
    elif ready_n == 0:
        if due_day and asof < due_day:
            status = f"待披露（统计期 {expected.isoformat()}）"
        elif due_day:
            status = f"落后披露{(asof - due_day).days}天"
        else:
            status = f"落后（{label}）"
    else:
        status = f"部分更新 {ready_n}/{due}（{label}）"

    if f == "M":
        disclosure = "月频法定披露：次月 10 日；「最新」列为统计期末，不是交易日"
    elif f == "Q":
        disclosure = "季频法定披露：季末次月 20 日；「最新」列为统计期末"
    else:
        disclosure = f"{label}按披露日判定，不用日频 3 天阈值"

    note_parts = [disclosure]
    if expected:
        note_parts.append(f"应有统计期 {expected.isoformat()}")
    if latest_release:
        note_parts.append(f"库内最新发布日 {latest_release.isoformat()}")
    if lagging and ready_n < due:
        show = "、".join(lagging[:4])
        if len(lagging) > 4:
            show += f" 等{len(lagging)}个"
        note_parts.append(f"未齐：{show}")

    return {
        "freq": f,
        "freq_label": label,
        "rows": rows,
        "series_count": due,
        "earliest": min(earliest_candidates) if earliest_candidates else None,
        "latest": latest,
        "latest_release": latest_release,
        "primary_source": primary,
        "status": status,
        "disclosure": disclosure,
        "note": "；".join(note_parts),
        "expected_period": expected,
        "ready": ready_n,
        "due": due,
    }


def _as_date(value: Any) -> date | None:
    from datetime import datetime

    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value)[:10]
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def band_catalog_name(freq: str) -> str:
    f = normalize_freq(freq)
    return {
        "D": "宏观·日频",
        "M": "宏观·月度",
        "Q": "宏观·季度",
        "W": "宏观·周频",
    }.get(f, f"宏观·{f}")


def band_definition(freq: str) -> str:
    f = normalize_freq(freq)
    if f == "D":
        return "日频利率/收益率。统计期与披露日同日；按日频滞后判定。"
    if f == "M":
        return (
            "月度宏观（PMI/CPI/社融等）。「最新」是统计期末，不是日频收盘日；"
            "法定披露多为次月 10 日，未到披露日不算落后。"
        )
    if f == "Q":
        return (
            "季度宏观（GDP 等）。「最新」是季末统计期；"
            "法定披露多为季末次月 20 日。"
        )
    return "宏观指标。按频率与披露周期判定，不把月/季当作日频。"
