"""一屏看板读库。查询结果交给纯函数组装。"""
from __future__ import annotations

import os
from datetime import date
from urllib.parse import unquote, urlparse

from core.lite_board import (
    CGB_10Y,
    CPI_CODE,
    PMI_CODE,
    PPI_CODE,
    assemble_lite_board,
)

BAR_SYMBOLS = (
    "000300.SH",
    "LITE:HS300",
    "LITE:DTWEXBGS",
    "LITE:DXY",
    "LITE:USDCNY",
    "LITE:USDJPY",
    "LITE:CN2Y",
    "LITE:US10Y",
    "LITE:GC",
    "LITE:CAD",
    "LITE:CL",
)


def _sql_in(codes: tuple[str, ...] | list[str]) -> str:
    return ", ".join("'" + code.replace("'", "") + "'" for code in codes)


def _connect_mysql():
    import pymysql

    url = os.environ["MYSQL_URL"]
    parsed = urlparse(url)
    return pymysql.connect(
        host=parsed.hostname or "mysql",
        port=parsed.port or 3306,
        user=unquote(parsed.username or "regime"),
        password=unquote(parsed.password or ""),
        database=(parsed.path or "/regime").lstrip("/") or "regime",
        charset="utf8mb4",
        connect_timeout=5,
    )


def _bars(query) -> dict[str, list[dict]]:
    rows = query(
        "SELECT symbol, toString(trade_date), argMax(close, available_at) "
        "FROM dwd.bar_daily "
        f"WHERE symbol IN ({_sql_in(BAR_SYMBOLS)}) "
        "GROUP BY symbol, trade_date ORDER BY symbol, trade_date"
    )
    grouped = {symbol: [] for symbol in BAR_SYMBOLS}
    for symbol, trade_date, close in rows:
        key = str(symbol)
        if key in grouped:
            grouped[key].append({"d": str(trade_date)[:10], "c": close})
    return grouped


def _macro(query, today: date) -> dict[str, list[dict]]:
    codes = (PMI_CODE, CPI_CODE, PPI_CODE, CGB_10Y)
    rows = query(
        "SELECT indicator_code, toString(period_end), toString(release_date), value "
        "FROM ods.macro_indicator FINAL "
        f"WHERE indicator_code IN ({_sql_in(codes)}) "
        "ORDER BY indicator_code, period_end"
    )
    grouped = {code: [] for code in codes}
    for code, period_end, release_date, value in rows:
        key = str(code)
        if key not in grouped:
            continue
        grouped[key].append({
            "d": str(period_end)[:10],
            "v": value,
            "release": str(release_date)[:10],
        })
    return grouped


def _pe(today: date) -> dict | None:
    try:
        conn = _connect_mysql()
    except Exception:
        return None
    try:
        import pymysql.cursors

        with conn.cursor(pymysql.cursors.DictCursor) as cur:
            cur.execute(
                "SELECT trade_date, pe, pe_percentile FROM ods_index_valuation_daily "
                "WHERE index_code=%s AND trade_date<=%s "
                "ORDER BY trade_date DESC LIMIT 1",
                ("SH000300", today.isoformat()),
            )
            row = cur.fetchone()
    except Exception:
        return None
    finally:
        conn.close()
    if not row or row.get("pe") is None:
        return None
    trade = row["trade_date"]
    return {
        "trade_date": trade.isoformat() if hasattr(trade, "isoformat") else str(trade)[:10],
        "pe": row["pe"],
        "pe_percentile": row.get("pe_percentile"),
    }


def _as_level(rows: list[dict], today: date) -> list[dict]:
    today_s = today.isoformat()
    out = []
    for row in rows or []:
        release = str(row.get("release") or "")[:10]
        if len(release) != 10 or release > today_s:
            continue
        out.append({"d": row["d"], "c": row["v"]})
    return out


def _snap(rows: list[dict]) -> dict | None:
    if not rows:
        return None
    last = rows[-1]
    return {"d": last["d"], "c": last["c"]}


def build_lite_board(query, today: date | None = None) -> dict:
    today = today or date.today()
    bars = _bars(query)
    macro = _macro(query, today)
    bundle = {
        "hs300_official": bars.get("000300.SH"),
        "hs300_lite": bars.get("LITE:HS300"),
        "pe": _pe(today),
        "dtwexbgs": bars.get("LITE:DTWEXBGS"),
        "dxy": _snap(bars.get("LITE:DXY") or []),
        "usdcny": _snap(bars.get("LITE:USDCNY") or []),
        "usdjpy": _snap(bars.get("LITE:USDJPY") or []),
        "cn10y": _as_level(macro.get(CGB_10Y), today),
        "cn2y": bars.get("LITE:CN2Y"),
        "us10y": bars.get("LITE:US10Y"),
        "pmi": macro.get(PMI_CODE),
        "cpi": macro.get(CPI_CODE),
        "ppi": macro.get(PPI_CODE),
        "gc": bars.get("LITE:GC"),
        "cad": bars.get("LITE:CAD"),
        "cl": bars.get("LITE:CL"),
    }
    return assemble_lite_board(bundle, today=today)
