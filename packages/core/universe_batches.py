"""沪深300、科创50成分与指数日频的分批取数计划。

日频不要求盘中时效。历史回补按行数预算拆开，避免单次导出触及行情接口的行数上限。
水位之后的增量只有少数交易日，同一预算下每批可以带更多标的。
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from pathlib import Path

# 已成功落盘的单文件最大 6138 行，目录里另有 5000 行这一档上限。
# 预算取 4500，让按工作日估算偏大时真实行数仍停在已验证的区间内。
ROW_BUDGET = 4500
# 长区间少放标的，避免单次调用超时。短增量区间可以放大。
MAX_NAMES_LONG = 40
MAX_NAMES_SHORT = 80
SHORT_WINDOW_DAYS = 20
HISTORY_START = date(2023, 10, 9)

# 成分名单低于该数量时视为没有取全，拒绝把残缺名单当成覆盖合同。
MIN_CONSTITUENTS = {"HS300": 250, "STAR50": 40}


@dataclass(frozen=True)
class QuoteBatch:
    pool: str
    seq: int
    symbols: tuple[str, ...]
    start: date
    end: date
    adjust_mode: str
    estimated_rows: int

    def as_dict(self) -> dict:
        item = asdict(self)
        item["symbols"] = list(self.symbols)
        item["start"] = self.start.isoformat()
        item["end"] = self.end.isoformat()
        return item


def estimate_trading_days(start: date, end: date) -> int:
    """用工作日估算行数。节假日会使真实行数更少，估算偏大则批次更碎，更稳。"""
    if end < start:
        raise ValueError("结束日早于开始日")
    span = (end - start).days + 1
    return max(1, (span * 5 + 6) // 7)


def union_symbols(*groups: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for group in groups:
        for raw in group:
            symbol = raw.strip().upper()
            if not symbol or symbol in seen:
                continue
            seen.add(symbol)
            out.append(symbol)
    return out


def _max_names(days: int) -> int:
    return MAX_NAMES_SHORT if days <= SHORT_WINDOW_DAYS else MAX_NAMES_LONG


def plan_quote_batches(
    symbols: list[str],
    start: date,
    end: date,
    *,
    pool: str,
    adjust_mode: str,
    budget: int = ROW_BUDGET,
) -> list[QuoteBatch]:
    """把一组标的拆成若干次 quote 调用。每个标的在区间内只出现在一个批次里。"""
    names = union_symbols(symbols)
    if not names or end < start:
        return []
    days = estimate_trading_days(start, end)
    if days > budget:
        mid = start + timedelta(days=(end - start).days // 2)
        if mid < start or mid >= end:
            raise ValueError("无法把区间拆到行数预算以内")
        left = plan_quote_batches(
            names, start, mid, pool=pool, adjust_mode=adjust_mode, budget=budget,
        )
        right = plan_quote_batches(
            names, mid + timedelta(days=1), end, pool=pool, adjust_mode=adjust_mode, budget=budget,
        )
        return _resequence(left + right, pool)
    names_fit = max(1, min(_max_names(days), budget // days))
    batches: list[QuoteBatch] = []
    for offset in range(0, len(names), names_fit):
        chunk = tuple(names[offset:offset + names_fit])
        batches.append(QuoteBatch(
            pool=pool,
            seq=len(batches) + 1,
            symbols=chunk,
            start=start,
            end=end,
            adjust_mode=adjust_mode,
            estimated_rows=len(chunk) * days,
        ))
    return batches


def _resequence(batches: list[QuoteBatch], pool: str) -> list[QuoteBatch]:
    out: list[QuoteBatch] = []
    for i, batch in enumerate(batches, start=1):
        out.append(QuoteBatch(
            pool=pool,
            seq=i,
            symbols=batch.symbols,
            start=batch.start,
            end=batch.end,
            adjust_mode=batch.adjust_mode,
            estimated_rows=batch.estimated_rows,
        ))
    return out


def build_coverage_plan(
    equity_symbols: list[str],
    index_symbols: list[str],
    *,
    history_start: date,
    history_end: date,
    incremental_start: date | None,
    covered: set[str],
) -> list[QuoteBatch]:
    """缺历史的标的从历史起点补到结束日。已有行情的标的只取增量窗口。"""
    equity = union_symbols(equity_symbols)
    indices = union_symbols(index_symbols)
    fresh_eq = [s for s in equity if s not in covered]
    known_eq = [s for s in equity if s in covered]
    fresh_ix = [s for s in indices if s not in covered]
    known_ix = [s for s in indices if s in covered]
    batches: list[QuoteBatch] = []
    batches.extend(plan_quote_batches(
        fresh_eq, history_start, history_end, pool="EQUITY_BACKFILL", adjust_mode="forward",
    ))
    batches.extend(plan_quote_batches(
        fresh_ix, history_start, history_end, pool="INDEX_BACKFILL", adjust_mode="none",
    ))
    if incremental_start is not None and incremental_start <= history_end:
        batches.extend(plan_quote_batches(
            known_eq, incremental_start, history_end, pool="EQUITY_INCREMENTAL", adjust_mode="forward",
        ))
        batches.extend(plan_quote_batches(
            known_ix, incremental_start, history_end, pool="INDEX_INCREMENTAL", adjust_mode="none",
        ))
    return batches


def coverage_gap(expected: list[str], loaded: list[str]) -> list[str]:
    have = {s.strip().upper() for s in loaded}
    return [s for s in union_symbols(expected) if s not in have]


def assert_complete_list(pool: str, symbols: list[str]) -> None:
    floor = MIN_CONSTITUENTS.get(pool)
    if floor is not None and len(union_symbols(symbols)) < floor:
        raise ValueError(f"{pool} 成分 {len(symbols)} 只，低于完整名单下限 {floor}")


def load_manifest(path: Path) -> dict | None:
    if not path.is_file():
        return None
    # utf-8-sig：兼容 Windows 编辑器/PowerShell 写入的 UTF-8 BOM，避免 json.loads 直接炸。
    return json.loads(path.read_text(encoding="utf-8-sig"))
