"""股票日线适配器：把一个源的响应收成统一行情行，或一条失败原因。

不访问外网。成交量在这里折成股。响应正文不向外返回。
"""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import date
from typing import Any

from .mcp_fallback import QUOTE_HEADER, is_empty_payload, mx_kline_rows, wind_kline_to_csv

STATUSES = ("成功", "空结果", "限流", "超时", "报错")
_ADJ = re.compile(r"[（(]前复权[）)]")


class QuoteResult:
    def __init__(self, rows: list[dict[str, str]] | None = None, status: str = "空结果"):
        self.rows = rows or []
        self.status = status if status in STATUSES else "报错"

    @property
    def ok(self) -> bool:
        return self.status == "成功" and bool(self.rows)


def failure_status(exc: BaseException) -> str:
    """只保留失败类别。异常原文可能带地址，不向外传。"""
    text = str(exc)
    if "429" in text or "限流" in text or "异常调用" in text:
        return "限流"
    lowered = text.lower()
    if isinstance(exc, TimeoutError) or "timeout" in lowered or "timed out" in lowered or "超时" in text:
        return "超时"
    return "报错"


def _payload_failure(payload: Any) -> str | None:
    if isinstance(payload, dict) and (payload.get("isError") or payload.get("error")):
        text = json.dumps(payload, ensure_ascii=False)
        if "429" in text or "限流" in text or "异常调用" in text:
            return "限流"
        return "报错"
    if is_empty_payload(payload):
        return "空结果"
    return None


def _clean_header(name: str) -> str:
    text = _ADJ.sub("", str(name or ""))
    return text.replace("(手)", "").replace("（手）", "").strip()


def _lots(header: str) -> bool:
    return "手" in header


def _cell(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _volume_shares(raw: str, header: str) -> str:
    text = _cell(raw).replace(",", "")
    if not text:
        return ""
    try:
        number = float(text)
    except ValueError:
        return text
    if _lots(header):
        number *= 100
    if number.is_integer():
        return str(int(number))
    return str(number)


def rows_from_table(header: list[str], body: list[list[Any]], source: str, symbol: str = "") -> list[dict[str, str]]:
    names = [_clean_header(item) for item in header]
    index = {name: i for i, name in enumerate(names)}

    def pick(row: list[Any], *keys: str) -> tuple[str, str]:
        for key in keys:
            pos = index.get(key)
            if pos is None or pos >= len(row):
                continue
            return _cell(row[pos]), header[pos] if pos < len(header) else key
        return "", ""

    rows: list[dict[str, str]] = []
    for raw in body:
        day, _ = pick(raw, "date", "日期", "TIME", "截止日")
        day = day[:10]
        if len(day) != 10:
            continue
        code, _ = pick(raw, "security_code", "代码")
        name, _ = pick(raw, "security_abbr", "简称")
        volume, volume_header = pick(raw, "成交量", "VOLUME")
        amount, _ = pick(raw, "成交额", "TURNOVER")
        row = {
            "security_abbr": name or symbol,
            "security_code": code or symbol,
            "date": day,
            "开盘价": pick(raw, "开盘价", "OPEN")[0],
            "最高价": pick(raw, "最高价", "HIGH")[0],
            "最低价": pick(raw, "最低价", "LOW")[0],
            "收盘价": pick(raw, "收盘价", "MATCH")[0],
            "昨收价": pick(raw, "昨收价")[0],
            "涨跌额": pick(raw, "涨跌额")[0],
            "涨跌幅": pick(raw, "涨跌幅")[0],
            "成交量": _volume_shares(volume, volume_header),
            "成交额": amount,
            "source": source,
        }
        if not row["收盘价"]:
            continue
        rows.append(row)
    return rows


def _csv_rows(text: str, source: str, symbol: str) -> list[dict[str, str]]:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) < 2:
        return []
    parsed = list(csv.reader(lines))
    return rows_from_table(parsed[0], parsed[1:], source, symbol)


def _markdown_rows(text: str, source: str, symbol: str) -> list[dict[str, str]]:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip().startswith("|")]
    if len(lines) < 2:
        return []

    def cells(line: str) -> list[str]:
        return [part.strip() for part in line.strip().strip("|").split("|")]

    header = cells(lines[0])
    if "security_code" not in [_clean_header(item) for item in header] and "security_code" not in header:
        return []
    body = []
    for line in lines[1:]:
        vals = cells(line)
        if not vals or all(set(part) <= {"-", ""} for part in vals):
            continue
        if len(vals) != len(header):
            continue
        body.append(vals)
    return rows_from_table(header, body, source, symbol)


def normalize_gangtise(payload: Any, symbol: str) -> QuoteResult:
    failed = _payload_failure(payload)
    if failed:
        return QuoteResult(status=failed)
    text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    rows = _markdown_rows(text, "GANGTISE", symbol) or _csv_rows(text, "GANGTISE", symbol)
    if not rows:
        return QuoteResult(status="空结果")
    return QuoteResult(rows, "成功")


def normalize_wind(payload: Any, symbol: str) -> QuoteResult:
    failed = _payload_failure(payload)
    if failed:
        return QuoteResult(status=failed)
    text = wind_kline_to_csv(payload, symbol, "WIND")
    rows = _csv_rows(text, "WIND", symbol) if text else []
    if not rows:
        return QuoteResult(status="空结果")
    return QuoteResult(rows, "成功")


def normalize_tinysoft(payload: Any, symbol: str) -> QuoteResult:
    failed = _payload_failure(payload)
    if failed:
        return QuoteResult(status=failed)
    rows: list[dict[str, str]] = []
    if isinstance(payload, str):
        rows = _markdown_rows(payload, "TINYSOFT", symbol) or _csv_rows(payload, "TINYSOFT", symbol)
    elif isinstance(payload, list):
        if payload and isinstance(payload[0], dict):
            header = list(payload[0].keys())
            body = [[item.get(key) for key in header] for item in payload]
            rows = rows_from_table(header, body, "TINYSOFT", symbol)
    elif isinstance(payload, dict):
        data = payload.get("data")
        if isinstance(data, list):
            return normalize_tinysoft(data, symbol)
        if isinstance(data, str):
            return normalize_tinysoft(data, symbol)
    if not rows:
        return QuoteResult(status="空结果")
    return QuoteResult(rows, "成功")


def normalize_mx(payload: Any, symbol: str) -> QuoteResult:
    """妙想（东财）单标的日行情。成交量/成交额已在解析层折成股/元。"""
    failed = _payload_failure(payload)
    if failed:
        return QuoteResult(status=failed)
    rows = mx_kline_rows(payload, symbol)
    if not rows:
        return QuoteResult(status="空结果")
    return QuoteResult(rows, "成功")


NORMALIZERS = {
    "gangtise_quote": normalize_gangtise,
    "wind_stock_kline": normalize_wind,
    "tinysoft_stock_daily": normalize_tinysoft,
    "mx_ashare_daily": normalize_mx,
}


def tiny_stock_id(symbol: str) -> str:
    code = symbol.strip().upper()
    if code.endswith(".SH"):
        return "SH" + code[:-3]
    if code.endswith(".SZ"):
        return "SZ" + code[:-3]
    if code.endswith(".BJ"):
        return "BJ" + code[:-3]
    return code


def tdate(day: date) -> int:
    return (day - date(1899, 12, 30)).days


def adapter_arguments(impl_name: str, symbol: str, start: date, end: date) -> dict[str, Any]:
    if impl_name == "gangtise_quote":
        return {
            "securities": symbol,
            "data_type": "daily",
            "adjust_mode": "forward",
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
        }
    if impl_name == "wind_stock_kline":
        return {
            "windcode": symbol,
            "begin_date": start.isoformat(),
            "end_date": end.isoformat(),
            "period": "10",
        }
    if impl_name == "tinysoft_stock_daily":
        return {
            "StockID": tiny_stock_id(symbol),
            "EndT": tdate(end),
            "Cycle": "tslcode:cy_day()",
        }
    if impl_name == "mx_ashare_daily":
        return {
            "query": (
                f"{symbol} {start.isoformat()}至{end.isoformat()} 的日线行情，"
                "返回交易日、开盘价、最高价、最低价、收盘价、成交量、成交额"
            )
        }
    raise KeyError(impl_name)


def rows_to_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(QUOTE_HEADER), lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({key: row.get(key, "") for key in QUOTE_HEADER})
    return buf.getvalue()


def ohlc_note(rows: list[dict[str, str]]) -> str:
    if not rows:
        return "无"
    for row in rows:
        try:
            high = float(row["最高价"])
            low = float(row["最低价"])
            close = float(row["收盘价"])
            open_ = float(row["开盘价"])
        except (KeyError, TypeError, ValueError):
            return "不完整"
        if high < low or close <= 0 or open_ <= 0:
            return "不完整"
    return "完整"


def _last_close(rows: list[dict[str, str]]) -> float | None:
    last = ""
    value = None
    for row in rows:
        day = row.get("date") or ""
        try:
            close = float(row.get("收盘价") or "")
        except ValueError:
            continue
        if day >= last:
            last = day
            value = close
    return value


def close_note(rows: list[dict[str, str]], reference: float | None, *, is_reference: bool) -> str:
    if not rows:
        return "无收盘"
    if is_reference:
        return "基准"
    close = _last_close(rows)
    if close is None or reference is None or reference == 0:
        return "无对照"
    gap = abs(close - reference) / abs(reference)
    if gap < 1e-8:
        return "一致"
    return f"相对差 {gap * 100:.4f}%"


def _present(rows: list[dict[str, str]], key: str) -> bool:
    return any((row.get(key) or "").strip() not in {"", "0", "0.0"} for row in rows)


def series_note(rows: list[dict[str, str]], key: str) -> str:
    if not rows:
        return "无"
    return "有" if _present(rows, key) else "无"
