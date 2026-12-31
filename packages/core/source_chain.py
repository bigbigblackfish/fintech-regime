"""股票日线取数链。顺序和启用存在登记表里；表空时仍用代码中的三源顺序。

调整只改链，不写行情，不写审计，不写水位。测试每个已启用源只调用一次。
"""
from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeout
from datetime import date, datetime, timedelta
from typing import Any, Callable

from .ingestion import connect_mysql
from .mcp_fallback import FETCH_CHAINS
from .quote_adapters import (
    NORMALIZERS,
    QuoteResult,
    adapter_arguments,
    close_note,
    failure_status,
    ohlc_note,
    series_note,
)

DATA_ITEM = "equity_daily"
PROBE_TIMEOUT_S = 20
_IMPL = {
    "GANGTISE": "gangtise_quote",
    "WIND": "wind_stock_kline",
    "TINYSOFT": "tinysoft_stock_daily",
    "MX": "mx_ashare_daily",
}


class ChainError(ValueError):
    pass


def known_impl(name: str) -> bool:
    return name in NORMALIZERS


def default_steps(data_item: str = DATA_ITEM) -> list[dict[str, Any]]:
    """登记表没有该数据项时使用。与 FETCH_CHAINS 的股票日线顺序一致。"""
    if data_item != DATA_ITEM:
        return []
    steps = []
    for index, item in enumerate(FETCH_CHAINS[DATA_ITEM], start=1):
        source = item["source"]
        steps.append({
            "adapter_id": f"eq_{source.lower()}",
            "data_item": DATA_ITEM,
            "source_code": source,
            "server_key": item["server"],
            "tool_name": item["tool"],
            "impl_name": _IMPL[source],
            "sort_no": index,
            "enabled": 1,
            "role": "daily",
            "updated_by": "",
            "updated_at": None,
            "last_probe": None,
        })
    return steps


def enabled_daily(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    picked = [
        step for step in steps
        if int(step.get("enabled") or 0) and step.get("role") == "daily"
    ]
    return sorted(picked, key=lambda step: int(step["sort_no"]))


def move_steps(steps: list[dict[str, Any]], adapter_id: str, direction: str) -> list[dict[str, Any]]:
    ordered = sorted(steps, key=lambda step: int(step["sort_no"]))
    index = next((i for i, step in enumerate(ordered) if step["adapter_id"] == adapter_id), None)
    if index is None:
        raise ChainError("链上没有这个源")
    offset = -1 if direction == "up" else 1
    other = index + offset
    if other < 0 or other >= len(ordered):
        return ordered
    ordered[index]["sort_no"], ordered[other]["sort_no"] = (
        ordered[other]["sort_no"], ordered[index]["sort_no"],
    )
    return sorted(ordered, key=lambda step: int(step["sort_no"]))


def set_enabled(steps: list[dict[str, Any]], adapter_id: str, enabled: bool) -> list[dict[str, Any]]:
    step = next((item for item in steps if item["adapter_id"] == adapter_id), None)
    if step is None:
        raise ChainError("链上没有这个源")
    if enabled:
        if step.get("role") == "archive":
            raise ChainError("历史源不能进入日常链")
        if not known_impl(str(step.get("impl_name") or "")):
            raise ChainError("没有对应实现，不能启用")
        step["enabled"] = 1
        return steps
    if step.get("role") == "daily":
        others = [
            item for item in steps
            if item["adapter_id"] != adapter_id
            and item.get("role") == "daily"
            and int(item.get("enabled") or 0)
        ]
        if not others:
            raise ChainError("至少保留一个日常源")
    step["enabled"] = 0
    return steps


def run_chain(
    steps: list[dict[str, Any]],
    fetch: Callable[[dict[str, Any]], QuoteResult],
) -> tuple[QuoteResult, list[str]]:
    """按启用顺序调用。空结果、报错、超时、限流换下一源。命中后不再调用后面的源。"""
    called: list[str] = []
    last = QuoteResult(status="空结果")
    for step in enabled_daily(steps):
        called.append(str(step["source_code"]))
        try:
            result = fetch(step)
        except Exception as exc:  # noqa: BLE001 — 单源失败换成下一源，不把原文继续传
            result = QuoteResult(status=failure_status(exc))
        last = result
        if result.ok:
            return result, called
    return last, called


def _connect():
    return connect_mysql(os.environ["MYSQL_URL"])


def _cursor(conn):
    import pymysql.cursors

    return conn.cursor(pymysql.cursors.DictCursor)


def _stamp(value: Any) -> str | None:
    if value is None:
        return None
    return str(value).replace("T", " ")[:19]


def load_steps(conn, data_item: str = DATA_ITEM) -> list[dict[str, Any]]:
    """读启用顺序。没有该数据项，或表还不存在时，用代码常量。"""
    try:
        with _cursor(conn) as cur:
            cur.execute(
                "SELECT a.adapter_id, a.data_item, a.source_code, a.server_key, a.tool_name, "
                "a.impl_name, c.sort_no, c.enabled, c.role, c.updated_by, c.updated_at "
                "FROM source_chain_item c "
                "JOIN source_adapter a ON a.adapter_id = c.adapter_id "
                "WHERE c.data_item=%s ORDER BY c.sort_no, a.adapter_id",
                (data_item,),
            )
            rows = list(cur.fetchall())
    except Exception:
        return default_steps(data_item)
    if not rows:
        return default_steps(data_item)
    steps = []
    for row in rows:
        item = dict(row)
        item["enabled"] = int(item.get("enabled") or 0)
        item["sort_no"] = int(item.get("sort_no") or 0)
        item["updated_at"] = _stamp(item.get("updated_at"))
        item["last_probe"] = None
        steps.append(item)
    _attach_probes(conn, data_item, steps)
    return steps


def _attach_probes(conn, data_item: str, steps: list[dict[str, Any]]) -> None:
    try:
        with _cursor(conn) as cur:
            cur.execute(
                "SELECT p.adapter_id, p.symbol, p.elapsed_ms, p.row_count, p.status, p.created_at "
                "FROM source_probe p "
                "JOIN ("
                "  SELECT adapter_id, MAX(probe_id) AS probe_id FROM source_probe "
                "  WHERE data_item=%s GROUP BY adapter_id"
                ") t ON t.probe_id = p.probe_id",
                (data_item,),
            )
            found = {row["adapter_id"]: row for row in cur.fetchall()}
    except Exception:
        return
    for step in steps:
        probe = found.get(step["adapter_id"])
        if not probe:
            continue
        step["last_probe"] = {
            "symbol": probe["symbol"],
            "elapsed_ms": int(probe["elapsed_ms"]),
            "row_count": int(probe["row_count"]),
            "status": probe["status"],
            "created_at": _stamp(probe["created_at"]),
        }


def enabled_source_codes(data_item: str = DATA_ITEM) -> list[str]:
    """采集入口。读不到登记表时按代码常量，停用的源不在返回值里。"""
    try:
        conn = _connect()
    except Exception:
        return [step["source_code"] for step in enabled_daily(default_steps(data_item))]
    try:
        return [step["source_code"] for step in enabled_daily(load_steps(conn, data_item))]
    finally:
        conn.close()


def _save_order(conn, steps: list[dict[str, Any]], operator: str) -> None:
    with _cursor(conn) as cur:
        for step in steps:
            cur.execute(
                "UPDATE source_chain_item SET sort_no=%s, enabled=%s, updated_by=%s "
                "WHERE data_item=%s AND adapter_id=%s",
                (
                    int(step["sort_no"]), int(step["enabled"]), operator[:64],
                    step["data_item"], step["adapter_id"],
                ),
            )
        conn.commit()


def update_chain(adapter_id: str, *, direction: str | None = None, enabled: bool | None = None, operator: str = "") -> list[dict[str, Any]]:
    conn = _connect()
    try:
        steps = load_steps(conn, DATA_ITEM)
        if direction:
            steps = move_steps(steps, adapter_id, direction)
        if enabled is not None:
            steps = set_enabled(steps, adapter_id, enabled)
        _save_order(conn, steps, operator or "web-ui")
        return load_steps(conn, DATA_ITEM)
    finally:
        conn.close()


def _public_row(result: QuoteResult, step: dict[str, Any], elapsed_ms: int, *, reference: float | None, is_reference: bool) -> dict[str, Any]:
    return {
        "adapter_id": step["adapter_id"],
        "source_code": step["source_code"],
        "elapsed_ms": elapsed_ms,
        "row_count": len(result.rows),
        "status": result.status,
        "ohlc_note": ohlc_note(result.rows) if result.ok else "无",
        "close_note": close_note(result.rows, reference, is_reference=is_reference) if result.ok else "无收盘",
        "volume_note": series_note(result.rows, "成交量") if result.ok else "无",
        "amount_note": series_note(result.rows, "成交额") if result.ok else "无",
    }


def _reference_close(rows: list[dict[str, str]]) -> float | None:
    last_day = ""
    value = None
    for row in rows:
        day = row.get("date") or ""
        try:
            close = float(row.get("收盘价") or "")
        except ValueError:
            continue
        if day >= last_day:
            last_day = day
            value = close
    return value


def probe_sources(
    symbol: str,
    start: date,
    end: date,
    call: Callable[[str, str, dict], Any],
    *,
    operator: str = "",
    timeout_s: int = PROBE_TIMEOUT_S,
) -> dict[str, Any]:
    """每个已启用日常源各请求一次。不改顺序，不写行情。"""
    if end < start or (end - start).days > 60:
        raise ChainError("测试区间不能长于 60 天")
    code = symbol.strip().upper()
    if not code:
        raise ChainError("缺少证券代码")
    conn = _connect()
    try:
        before = [step["adapter_id"] for step in load_steps(conn, DATA_ITEM)]
        steps = enabled_daily(load_steps(conn, DATA_ITEM))
        rows_out: list[dict[str, Any]] = []
        reference: float | None = None
        for step in steps:
            impl = str(step["impl_name"])
            normalize = NORMALIZERS.get(impl)
            if normalize is None:
                result = QuoteResult(status="报错")
                elapsed = 0
            else:
                result, elapsed = _call_one(step, code, start, end, call, normalize, timeout_s)
            is_reference = reference is None and result.ok
            if is_reference:
                reference = _reference_close(result.rows)
            public = _public_row(
                result, step, elapsed, reference=reference, is_reference=is_reference,
            )
            rows_out.append(public)
            with _cursor(conn) as cur:
                cur.execute(
                    "INSERT INTO source_probe "
                    "(data_item, adapter_id, symbol, start_date, end_date, elapsed_ms, row_count, "
                    "status, ohlc_note, close_note, volume_note, amount_note) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (
                        DATA_ITEM, step["adapter_id"], code, start, end,
                        public["elapsed_ms"], public["row_count"], public["status"],
                        public["ohlc_note"], public["close_note"],
                        public["volume_note"], public["amount_note"],
                    ),
                )
            conn.commit()
        after = load_steps(conn, DATA_ITEM)
        return {
            "symbol": code,
            "start": start.isoformat(),
            "end": end.isoformat(),
            "rows": rows_out,
            "chain": after,
            "order_unchanged": [step["adapter_id"] for step in after] == before,
        }
    finally:
        conn.close()


def _call_one(step, symbol, start, end, call, normalize, timeout_s: int) -> tuple[QuoteResult, int]:
    started = datetime.now()

    def invoke() -> Any:
        arguments = adapter_arguments(str(step["impl_name"]), symbol, start, end)
        return call(str(step["server_key"]), str(step["tool_name"]), arguments)

    pool = ThreadPoolExecutor(max_workers=1)
    future = pool.submit(invoke)
    try:
        payload = future.result(timeout=timeout_s)
    except FuturesTimeout:
        pool.shutdown(wait=False, cancel_futures=True)
        return QuoteResult(status="超时"), timeout_s * 1000
    except Exception as exc:  # noqa: BLE001
        pool.shutdown(wait=False, cancel_futures=True)
        return QuoteResult(status=failure_status(exc)), _elapsed(started)
    pool.shutdown(wait=False, cancel_futures=True)
    return normalize(payload, symbol), _elapsed(started)


def _elapsed(started: datetime) -> int:
    return max(0, int((datetime.now() - started).total_seconds() * 1000))


def default_probe_window(today: date | None = None) -> tuple[date, date]:
    end = today or date.today()
    return end - timedelta(days=60), end
