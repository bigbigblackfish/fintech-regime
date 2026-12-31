"""Gangtise fund_flow 文本解析与分批。不访问网络，不写库。"""
from __future__ import annotations

import csv
import io
import re
from datetime import date, timedelta

SOURCE = "GANGTISE_FUNDFLOW"
ROW_CAP = 10000
# 网关在大约 80 行以上只回「展示前/后」样例，且不给下载地址。单批按日历天封顶，留出余量。
MAX_INLINE_ROWS = 64

_UNIT = re.compile(r"（.*?）|\(.*?\)")
_COUNT = re.compile(r"共\s*(\d+)\s*行")

COLUMNS = {
    "security_code": "security_code",
    "date": "trade_date",
    "小单净流入金额": "small_net",
    "中单净流入金额": "medium_net",
    "大单净流入金额": "large_net",
    "特大单净流入金额": "super_large_net",
    "主力净流入": "main_net_inflow",
}
AMOUNT_FIELDS = (
    "small_net",
    "medium_net",
    "large_net",
    "super_large_net",
    "main_net_inflow",
)


def normalize_header(name: str) -> str:
    return _UNIT.sub("", str(name or "")).strip()


def code_index(codes: list[str]) -> dict[str, str]:
    """把库内代码收成查找表。带交易所后缀的返回值落回已有主键。"""
    index: dict[str, str] = {}
    for code in codes:
        stored = str(code or "").strip()
        if not stored:
            continue
        upper = stored.upper()
        index[upper] = stored
        index.setdefault(upper.split(".")[0], stored)
    return index


def canonical_code(raw: str, index: dict[str, str]) -> str:
    text = str(raw or "").strip().upper()
    if not text:
        return ""
    if text in index:
        return index[text]
    return index.get(text.split(".")[0], "")


def incremental_window(last: date | None, closed: date) -> tuple[date, date] | None:
    """已跟踪池的下一天到最近收盘日。没有代码或已追上时不取数。"""
    if last is None:
        raise ValueError("没有已跟踪的资金流代码，不扩大到全市场")
    start = last + timedelta(days=1)
    if start > closed:
        return None
    return start, closed


def plan_batches(
    codes: list[str],
    start: date,
    end: date,
    *,
    max_rows: int = MAX_INLINE_ROWS,
    symbol_batch: int | None = None,
    day_span: int | None = None,
) -> list[tuple[list[str], date, date]]:
    """按代码和日期切开。单批日历天数乘以代码数不超过完整返回的行数。"""
    if start > end or not codes:
        return []
    if max_rows < 1:
        raise ValueError("分批大小必须为正")
    span = (end - start).days + 1
    if day_span is None:
        day_span = min(span, max_rows)
    if symbol_batch is None:
        symbol_batch = max(1, max_rows // max(day_span, 1))
    if symbol_batch < 1 or day_span < 1:
        raise ValueError("分批大小必须为正")
    windows: list[tuple[date, date]] = []
    cur = start
    while cur <= end:
        stop = min(end, cur + timedelta(days=day_span - 1))
        windows.append((cur, stop))
        cur = stop + timedelta(days=1)
    batches: list[tuple[list[str], date, date]] = []
    for offset in range(0, len(codes), symbol_batch):
        chunk = list(codes[offset:offset + symbol_batch])
        for win_start, win_end in windows:
            batches.append((chunk, win_start, win_end))
    return batches


def _markdown_rows(text: str) -> list[dict[str, str]]:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip().startswith("|")]
    if len(lines) < 2:
        return []

    def cells(line: str) -> list[str]:
        return [part.strip() for part in line.strip().strip("|").split("|")]

    header = cells(lines[0])
    if "security_code" not in header:
        return []
    rows: list[dict[str, str]] = []
    for line in lines[1:]:
        vals = cells(line)
        if not vals or all(set(part) <= {"-", ""} for part in vals):
            continue
        if len(vals) != len(header):
            continue
        rows.append(dict(zip(header, vals)))
    return rows


def _csv_rows(text: str) -> list[dict[str, str]]:
    sample = text.lstrip("\ufeff").lstrip()
    if "security_code" not in sample.splitlines()[0]:
        return []
    reader = csv.DictReader(io.StringIO(sample))
    if not reader.fieldnames or "security_code" not in reader.fieldnames:
        return []
    return [dict(row) for row in reader]


def parse_fund_flow_text(
    text: str,
    known: dict[str, str] | set[str],
    *,
    start: date | None = None,
    end: date | None = None,
) -> list[dict]:
    """解析 Markdown 表或 CSV。样例截断、超限、窗外行都不入库。"""
    source = text if isinstance(text, str) else str(text or "")
    if "展示前" in source:
        raise ValueError("资金流只返回了样例，拒绝入库")
    counted = _COUNT.search(source)
    if counted and int(counted.group(1)) > ROW_CAP:
        raise ValueError(f"资金流返回 {counted.group(1)} 行，超过 {ROW_CAP}，拒绝入库")
    index = known if isinstance(known, dict) else code_index(list(known))
    raw_rows = _markdown_rows(source) or _csv_rows(source)
    seen: dict[tuple[str, str], dict] = {}
    for rec in raw_rows:
        mapped: dict[str, str] = {}
        for key, value in rec.items():
            field = COLUMNS.get(normalize_header(key))
            if field:
                mapped[field] = str(value or "").strip()
        code = canonical_code(mapped.get("security_code", ""), index)
        day_text = mapped.get("trade_date", "")[:10]
        if not code or not day_text:
            continue
        try:
            day = date.fromisoformat(day_text)
        except ValueError:
            continue
        if start is not None and day < start:
            continue
        if end is not None and day > end:
            continue
        item: dict = {"trade_date": day.isoformat(), "security_code": code}
        try:
            for field in AMOUNT_FIELDS:
                raw_value = mapped.get(field, "")
                item[field] = None if raw_value == "" else float(raw_value.replace(",", ""))
        except ValueError:
            continue
        if item["main_net_inflow"] is None:
            continue
        seen[(item["trade_date"], code)] = item
    if len(seen) > ROW_CAP:
        raise ValueError(f"资金流解析出 {len(seen)} 行，超过 {ROW_CAP}，拒绝入库")
    return list(seen.values())
