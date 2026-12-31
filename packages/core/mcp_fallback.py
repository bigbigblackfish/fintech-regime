"""多源取数：当前源空结果或报错时，按链换下一个已注册源。"""
from __future__ import annotations

import csv
import io
import re
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

# 每类的尝试顺序。前面的源是当前主链，后面的只在失败或空数据时调用。
# MX（东财妙想）为末位降级：独立供应商 + 独立 em_api_key，不经学校网关。
# 已知限制（2026-11-22 实测）：单标的查询稳定（~3s）；批量 329 只掉标约 1%
# 且缺失集不稳定；返回值带中文单位；复权口径响应不标注、未验证。
# 危险缺陷（2026-11-22 二轮补试实锤）：名称映射可能把指数码解析成同号股票
# 且回显请求码——000919.SH 被解析成金陵药业(000919.SZ)，严格代码匹配挡不住。
# 指数类 MX 结果必须核对标的名/价格量级，错贴数据按本节结论清理（docs/46 §7）。
FETCH_CHAINS: dict[str, list[dict[str, str]]] = {
    "equity_daily": [
        {"source": "GANGTISE", "server": "http-service-gangtise", "tool": "quote"},
        {"source": "WIND", "server": "wind-stock", "tool": "get_stock_kline"},
        {"source": "TINYSOFT", "server": "http-service-tinysoft", "tool": "TS_Get_StockQuotes_Daily"},
        {"source": "MX", "server": "mx-ds-mcp", "tool": "mx_ashare_finance_data"},
    ],
    "index_daily": [
        {"source": "GANGTISE", "server": "http-service-gangtise", "tool": "quote"},
        {"source": "TINYSOFT", "server": "http-service-tinysoft", "tool": "TS_Get_IndexQuotes_Daily"},
        # Wind 2026-12-08 起断流（实测 402 积分余额不足），2026-12-21 降到学校链之后；
        # 恢复后仍排在 MX 之前（学校链优先）。腾讯 Lite 备链见 CHAIN_DESCRIPTIONS。
        {"source": "WIND", "server": "wind-index", "tool": "get_index_kline"},
        # MX（东财妙想）绝对末位：独立供应商。指数结果有错贴风险，
        # 落库前须核对标的名与价格量级（docs/46 §7）。
        {"source": "MX", "server": "mx-ds-mcp", "tool": "mx_index_block_finance_data"},
    ],
    "macro": [
        {"source": "JY", "server": "http-service-JY", "tool": "MacroIndustryData"},
        {"source": "WIND", "server": "wind-economic", "tool": "query_economic_indicator_data"},
        {"source": "MX", "server": "mx-ds-mcp", "tool": "mx_macro_data"},
    ],
    "news": [
        {"source": "GANGTISE", "server": "http-service-gangtise", "tool": "announcement"},
        {"source": "JY", "server": "http-service-JY", "tool": "NewsDataQuery"},
        {"source": "WIND", "server": "wind-news", "tool": "get_financial_news"},
    ],
}

QUOTE_HEADER = [
    "security_abbr", "security_code", "date", "开盘价", "最高价", "最低价", "收盘价",
    "昨收价", "涨跌额", "涨跌幅", "成交量", "成交额", "source",
]


def is_empty_payload(payload: Any) -> bool:
    if payload is None:
        return True
    if isinstance(payload, str):
        text = payload.strip()
        return not text or text in {"null", "[]", "{}"}
    if isinstance(payload, list):
        return len(payload) == 0
    if isinstance(payload, dict):
        if payload.get("error"):
            return True
        data = payload.get("data")
        if isinstance(data, dict) and "rows" in data:
            return len(data.get("rows") or []) == 0
        if "rows" in payload:
            return len(payload.get("rows") or []) == 0
    return False


def first_available(steps: list[tuple[str, Callable[[], Any]]]) -> tuple[str, Any, list[dict[str, Any]]]:
    """按顺序调用。空结果和异常都记下来，并继续下一个源。"""
    attempts: list[dict[str, Any]] = []
    for name, fn in steps:
        try:
            payload = fn()
        except Exception as exc:  # noqa: BLE001 — 降级必须吞掉单源失败
            attempts.append({"source": name, "ok": False, "reason": str(exc)[:240]})
            continue
        if is_empty_payload(payload):
            attempts.append({"source": name, "ok": False, "reason": "空结果"})
            continue
        attempts.append({"source": name, "ok": True, "reason": ""})
        return name, payload, attempts
    return "", None, attempts


# 各类降级链的一句话说明（基础数据「取数降级」列展示）。
CHAIN_DESCRIPTIONS: dict[str, str] = {
    "equity_daily": (
        "个股日 K：主链 MCP 按序尝试，空结果或报错才换下一源，不跨源拼表；"
        "主链失败后可由备链腾讯/新浪写入影子表并白名单提升。"
    ),
    "index_daily": (
        "指数日 K：主链 MCP 按序尝试，空结果或报错才换下一源，不跨源拼表；"
        "Wind 断流后已降到学校链之后；妙想 MX 为绝对末位（指数结果需核对名称量级）；"
        "中证编制代码用 .CSI；"
        "主链失败后由腾讯 Lite 备链（csi_index 步）写影子表并白名单提升。"
    ),
    "macro": (
        "宏观 MCP 链 JY MacroIndustryData → Wind query_economic_indicator_data → MX mx_macro_data："
        "源端有日/月序列（实测可取）；应用须显式采集入库，勿只当目录装饰。"
    ),
    "macro_daily": (
        "宏观·日频：sch_macro / MCP_MACRO 按 JY → Wind → MX 降级采集写入 ods_macro_indicator；"
        "中债 10Y 码 600020013 / Wind S0059749。备链东财不含日频利率。"
    ),
    "macro_monthly": (
        "宏观·月/季：MCP_MACRO 主链 JY→Wind→MX 入库；"
        "备链东财可补 MACRO_MAP 内 PMI/CPI/PPI 缺失期。"
        "按法定披露周期判定，不用日频 3 天。"
    ),
    "news": (
        "资讯：主链 MCP 公告/新闻按序尝试；"
        "备链可用新浪滚动写入影子表并提升（含情感）。"
    ),
}


def chain_labels(kind: str) -> list[str]:
    # 宏观日/月均展示 JY→Wind→MX（源端有数）；入库是否接通见 chain_description。
    key = "macro" if kind in ("macro_daily", "macro_monthly", "macro") else kind
    return [f"{step['source']} {step['tool']}" for step in FETCH_CHAINS.get(key, [])]


def chain_description(kind: str) -> str:
    return CHAIN_DESCRIPTIONS.get(kind, "")


def wind_kline_to_csv(payload: Any, symbol: str, source: str = "WIND") -> str:
    """把 Wind K 线列对齐到行情 CSV。MATCH 是收盘。"""
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        return ""
    columns = [str(c.get("name") or "") for c in data.get("columns") or []]
    index = {name: i for i, name in enumerate(columns)}
    if "TIME" not in index or "MATCH" not in index:
        return ""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(QUOTE_HEADER)
    for raw in data.get("rows") or []:
        def cell(name: str) -> str:
            pos = index.get(name)
            if pos is None or pos >= len(raw) or raw[pos] is None:
                return ""
            return str(raw[pos])

        when = cell("TIME")[:10]
        if not when:
            continue
        volume = cell("VOLUME")
        amount = cell("TURNOVER")
        writer.writerow([
            symbol, symbol, when,
            cell("OPEN") or cell("MATCH"),
            cell("HIGH") or cell("MATCH"),
            cell("LOW") or cell("MATCH"),
            cell("MATCH"),
            "", "", "",
            volume, amount, source,
        ])
    text = buf.getvalue()
    if text.count("\n") < 2:
        return ""
    return text


def _tdate(day: date) -> int:
    return (day - date(1899, 12, 30)).days


# ── 妙想 MX：单标的日行情解析 ──────────────────────────────────────────────
# 响应形态（2026-11-22 实测）：{"data": [块, ...]}。
# 日行情块：columns[0] = "平安银行(000001.SZ)"，columns[1:] = "2026-11-20(日)" 日期列，
# items = [["收盘价", "12.22元", ...], ["开盘价", ...], ...] 指标为行。
# 另有区间涨跌块 / BOLL 块，按"含收盘价指标行"筛出日行情块。
_MX_CODE = re.compile(r"[（(]([0-9A-Z.]{6,12})[)）]")
_MX_DATE = re.compile(r"^(\d{4}-\d{2}-\d{2})")
_MX_UNIT_FACTORS = {
    "亿手": 1e10, "万手": 1e6, "亿股": 1e8, "万股": 1e4,
    "手": 1e2, "股": 1.0, "亿元": 1e8, "万元": 1e4,
    "亿": 1e8, "万": 1e4, "元": 1.0, "%": 1.0, "": 1.0,
}


def mx_number(text: Any) -> str:
    """妙想数值带中文单位：'33.57元'→'33.57'；'2.135亿股'→'213500000'；'25.82亿'→'2582000000'。

    解析不了返回空串（保留原样交给上游判空），不做猜测。
    """
    raw = str(text or "").strip().replace(",", "")
    if not raw:
        return ""
    m = re.match(r"^(-?\d+(?:\.\d+)?)\s*(亿手|万手|亿股|万股|手|股|亿元|万元|亿|万|元|%)?$", raw)
    if not m:
        return ""
    # round 消除 2.135*1e8=213499999.99999997 一类的浮点噪声
    number = round(float(m.group(1)) * _MX_UNIT_FACTORS[m.group(2) or ""], 6)
    if number.is_integer():
        return str(int(number))
    return str(number)


def mx_kline_rows(payload: Any, symbol: str) -> list[dict[str, str]]:
    """妙想单标的日行情 → 统一行情行。security_code 用请求代码，不信妙想的名称映射。"""
    if not isinstance(payload, dict):
        return []
    blocks = payload.get("data")
    if not isinstance(blocks, list):
        return []
    code = symbol.strip().upper()
    for block in blocks:
        rows = _mx_block_rows(block, code_override=code)
        if rows:
            return rows
    return []


def mx_kline_rows_multi(payload: Any) -> list[dict[str, str]]:
    """妙想批量日行情 → 统一行情行（每股一块）。

    覆盖两种实测形态：
    - 每股一块：columns[0]=名称(代码)，指标为行（OHLCV 请求的常见形态）
    - 单表形态：columns[0]=指标名（如"收盘价"），股票为行（专查形态，仅收盘）
    security_code 取响应里的代码——批量按纯代码请求时回显可靠；
    名称映射改码的行对不上请求清单，由调用方核对丢弃。
    """
    if not isinstance(payload, dict):
        return []
    blocks = payload.get("data")
    if not isinstance(blocks, list):
        return []
    rows: list[dict[str, str]] = []
    for block in blocks:
        rows.extend(_mx_block_rows(block))
        rows.extend(_mx_metric_table_rows(block))
    return rows


def _mx_block_rows(
    block: Any,
    code_override: str = "",
) -> list[dict[str, str]]:
    """形态一：columns[0]=名称(代码)，columns[1:]=日期，items=指标行。"""
    if not isinstance(block, dict):
        return []
    columns = [str(c or "") for c in block.get("columns") or []]
    items = block.get("items") or []
    if len(columns) < 2 or not items:
        return []
    metrics: dict[str, list] = {}
    for it in items:
        if isinstance(it, list) and it and isinstance(it[0], str):
            metrics.setdefault(it[0].strip(), it)
    if "收盘价" not in metrics:
        return []
    head = columns[0]
    m = _MX_CODE.search(head)
    if code_override:
        code = code_override
        name = _MX_CODE.sub("", head).strip() or code
    elif m:
        code = m.group(1).upper()
        name = _MX_CODE.sub("", head).strip() or code
    else:
        return []

    def val(metric: str, pos: int) -> str:
        arr = metrics.get(metric) or []
        return mx_number(arr[pos]) if pos < len(arr) else ""

    rows: list[dict[str, str]] = []
    for pos, col in enumerate(columns[1:], start=1):
        dm = _MX_DATE.match(col.strip())
        if not dm:
            continue
        close = val("收盘价", pos)
        if not close:
            continue
        rows.append({
            "security_abbr": name,
            "security_code": code,
            "date": dm.group(1),
            "开盘价": val("开盘价", pos) or close,
            "最高价": val("最高价", pos) or close,
            "最低价": val("最低价", pos) or close,
            "收盘价": close,
            "昨收价": "",
            "涨跌额": "",
            "涨跌幅": "",
            "成交量": val("成交量", pos),
            "成交额": val("成交额", pos),
            "source": "MX",
        })
    return rows


def _mx_metric_table_rows(block: Any) -> list[dict[str, str]]:
    """形态二：columns[0]=指标名（收盘价），items=股票行 [名称(代码), 值...]。"""
    if not isinstance(block, dict):
        return []
    columns = [str(c or "") for c in block.get("columns") or []]
    items = block.get("items") or []
    if len(columns) < 2 or not items or columns[0].strip() != "收盘价":
        return []
    rows: list[dict[str, str]] = []
    for it in items:
        if not isinstance(it, list) or not it or not isinstance(it[0], str):
            continue
        m = _MX_CODE.search(it[0])
        if not m:
            continue
        code = m.group(1).upper()
        name = _MX_CODE.sub("", it[0]).strip() or code
        for pos in range(1, min(len(it), len(columns))):
            dm = _MX_DATE.match(columns[pos].strip())
            if not dm:
                continue
            close = mx_number(it[pos])
            if not close:
                continue
            rows.append({
                "security_abbr": name,
                "security_code": code,
                "date": dm.group(1),
                "开盘价": close,
                "最高价": close,
                "最低价": close,
                "收盘价": close,
                "昨收价": "",
                "涨跌额": "",
                "涨跌幅": "",
                "成交量": "",
                "成交额": "",
                "source": "MX",
            })
    return rows


def mx_kline_to_csv(payload: Any, symbol: str, source: str = "MX") -> str:
    rows = mx_kline_rows(payload, symbol)
    if not rows:
        return ""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(QUOTE_HEADER)
    for row in rows:
        writer.writerow([row.get(key, "") for key in QUOTE_HEADER])
    return buf.getvalue()


def quote_csv_mx_batch(
    symbols: list[str],
    start: date,
    end: date,
    call: Callable[[str, str, dict], Any],
    *,
    kind: str = "equity_daily",
    on_progress: Callable[[int, int, str], None] | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """妙想批量取数 + 掉标单查补漏。

    2026-11-22 实测：批量一次覆盖全池（329 只 6s）但掉标约 1% 且缺失集
    不稳定；掉标股单查稳定可补。多标的形态日期列在 ~38 个交易日处
    静默截断（3 年窗只回最近 38 天），因此按 28 天分片逐片批量；
    单标的形态无此限制（758 交易日全量）。流程：
      1) 纯代码按 ≤28 天分片批量调用（妙想会按名称映射改码，响应代码回显可靠）；
      2) 对照请求清单找缺失，逐只单查补回（单查带完整窗口）；
      3) 再补一轮仍缺的（间歇性失败如 601059.SH），记 attempts 交上游。
    只输出请求清单里的代码——妙想映射出来的陌生代码自然丢弃。
    """
    wanted = [str(s or "").strip().upper() for s in symbols if str(s or "").strip()]
    if not wanted or start > end:
        return "", []
    attempts: list[dict[str, Any]] = []
    chain_name = "equity_daily" if kind == "equity_daily" else "index_daily"
    step = next(
        (item for item in FETCH_CHAINS[chain_name] if item["source"] == "MX"),
        None,
    )
    if step is None:
        return "", [{"source": "MX", "ok": False, "reason": "源未注册"}]
    word = "日线行情" if kind == "equity_daily" else "日行情"
    fields = "交易日、开盘价、最高价、最低价、收盘价、成交量、成交额"

    got: dict[str, list[dict[str, str]]] = {}
    wanted_set = set(wanted)

    def _batch_window(c_start: date, c_end: date) -> None:
        batch_query = (
            "、".join(wanted) + f" {c_start.isoformat()}至{c_end.isoformat()} 的{word}，返回股票代码、{fields}"
        )
        try:
            payload = call(step["server"], step["tool"], {"query": batch_query})
            for row in mx_kline_rows_multi(payload):
                code = row["security_code"]
                if code in wanted_set:
                    got.setdefault(code, []).append(row)
            attempts.append({"source": "MX", "ok": True, "mode": "batch", "symbols": len(got)})
        except Exception as exc:  # noqa: BLE001 — 批量失败转单查逐只补
            attempts.append({"source": "MX", "ok": False, "mode": "batch", "reason": str(exc)[:160]})

    chunk_start = start
    while chunk_start <= end:
        chunk_end = min(chunk_start + timedelta(days=27), end)
        _batch_window(chunk_start, chunk_end)
        chunk_start = chunk_end + timedelta(days=1)

    for round_no in (1, 2):
        missing = [s for s in wanted if s not in got]
        if not missing:
            break
        for index, sym in enumerate(missing, start=1):
            if on_progress:
                try:
                    on_progress(index, len(missing), sym)
                except Exception:  # noqa: BLE001 — 进度回调失败不影响取数
                    pass
            query = f"{sym} {start.isoformat()}至{end.isoformat()} 的{word}，返回{fields}"
            try:
                payload = call(step["server"], step["tool"], {"query": query})
                # 严格代码匹配：回显码 ≠ 请求码说明妙想按名称映射到了别的标的，
                # 宁可留缺交给下一轮/上游记录，也不能把错股数据贴到请求代码上。
                rows = [r for r in mx_kline_rows_multi(payload) if r["security_code"] == sym]
                if rows:
                    got[sym] = rows
                    attempts.append({"source": "MX", "ok": True, "mode": f"single-r{round_no}", "symbol": sym})
                else:
                    attempts.append({"source": "MX", "ok": False, "mode": f"single-r{round_no}", "symbol": sym, "reason": "空结果或代码不匹配"})
            except Exception as exc:  # noqa: BLE001
                attempts.append({"source": "MX", "ok": False, "mode": f"single-r{round_no}", "symbol": sym, "reason": str(exc)[:160]})

    rows_all = [row for sym in wanted for row in got.get(sym, [])]
    if not rows_all:
        return "", attempts
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(QUOTE_HEADER)
    for row in rows_all:
        writer.writerow([row.get(key, "") for key in QUOTE_HEADER])
    return buf.getvalue(), attempts


def csv_last_dates(text: str) -> dict[str, str]:
    last: dict[str, str] = {}
    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    if not lines or "security_code" not in lines[0]:
        return last
    for row in csv.DictReader(io.StringIO("\n".join(lines))):
        code = (row.get("security_code") or "").strip().upper()
        day = (row.get("date") or "")[:10]
        if code and len(day) == 10 and day > last.get(code, ""):
            last[code] = day
    return last


def symbols_not_reaching(symbols: list[str], text: str, end: date) -> list[str]:
    """返回没有铺到结束日的代码。空表和较短的日期都算未完成。"""
    last = csv_last_dates(text)
    floor = end.isoformat()
    missing: list[str] = []
    for raw in symbols:
        code = raw.strip().upper()
        if not code:
            continue
        if last.get(code, "") < floor:
            missing.append(code)
    return missing


def _tinysoft_to_csv(payload: Any, symbol: str, source: str) -> str:
    """天软 JSON 行 → 行情 CSV（2026-12-21 实测口径）。

    TS_Get_StockQuotes_Daily 用 DataID 数组返回的行是
    [{代码, 截止日, 开盘价, 最高价, 最低价, 收盘价, 成交量, 成交金额}]，
    成交量已是股口径（SZ000001 2026-12-18 实测 144,301,838 股）。
    昨收/涨跌额/涨跌幅工具不提供，留空由下游按缺列处理，不造数。
    """
    if not isinstance(payload, list):
        return ""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(QUOTE_HEADER)
    written = 0
    for row in payload:
        if not isinstance(row, dict):
            continue
        day = str(row.get("截止日") or "")[:10]
        close = row.get("收盘价")
        if len(day) != 10 or close in (None, ""):
            continue
        writer.writerow([
            "", symbol, day,
            row.get("开盘价"), row.get("最高价"), row.get("最低价"), close,
            "", "", "",
            row.get("成交量"), row.get("成交金额"), source,
        ])
        written += 1
    return buf.getvalue() if written else ""


def payload_to_csv(payload: Any, symbol: str, source: str) -> str:
    if source == "MX":
        return mx_kline_to_csv(payload, symbol, source)
    text = wind_kline_to_csv(payload, symbol, source)
    if text:
        return text
    if source == "TINYSOFT":
        text = _tinysoft_to_csv(payload, symbol, source)
        if text:
            return text
    if isinstance(payload, str):
        lines = [ln for ln in payload.splitlines() if ln.strip()]
        if lines and "security_code" in lines[0]:
            return payload if payload.endswith("\n") else payload + "\n"
    return ""


def fallback_source_names(kind: str = "index_daily") -> list[str]:
    chain_name = "equity_daily" if kind == "equity_daily" else "index_daily"
    return [step["source"] for step in FETCH_CHAINS[chain_name] if step["source"] != "GANGTISE"]


def quote_csv_one_source(
    symbols: list[str],
    start: date,
    end: date,
    call: Callable[[str, str, dict], Any],
    *,
    source: str,
    available_servers: set[str] | None = None,
    kind: str = "index_daily",
    on_progress: Callable[[int, int, str], None] | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """只从一个降级源取数，不与其他源拼表。"""
    chain_name = "equity_daily" if kind == "equity_daily" else "index_daily"
    step = next(
        (
            item for item in FETCH_CHAINS[chain_name]
            if item["source"] == source
            and (available_servers is None or item["server"] in available_servers)
        ),
        None,
    )
    if step is None:
        return "", [{"source": source, "ok": False, "reason": "源未注册"}]

    attempts: list[dict[str, Any]] = []
    blocks: list[str] = []
    header_written = False
    total = len(symbols)
    for index, symbol in enumerate(symbols, start=1):
        if on_progress and (index == 1 or index == total or index % 10 == 0):
            try:
                on_progress(index, total, symbol)
            except Exception:  # noqa: BLE001 — 进度回调失败不影响取数
                pass
        def wind_call(sym: str = symbol) -> Any:
            args = {
                "windcode": sym,
                "begin_date": start.isoformat(),
                "end_date": end.isoformat(),
                "period": "10",
            }
            if kind == "equity_daily":
                return call("wind-stock", "get_stock_kline", args)
            index_payload = None
            index_error: Exception | None = None
            try:
                index_payload = call("wind-index", "get_index_kline", args)
            except Exception as exc:  # noqa: BLE001
                index_error = exc
            if not is_empty_payload(index_payload):
                return index_payload
            try:
                stock_payload = call("wind-stock", "get_stock_kline", args)
            except Exception:
                if index_error:
                    raise index_error
                raise
            if is_empty_payload(stock_payload) and index_error and is_empty_payload(index_payload):
                raise index_error
            return stock_payload if not is_empty_payload(stock_payload) else index_payload

        def tiny_id_of(sym: str) -> str:
            if sym.endswith(".SH"):
                return "SH" + sym[:-3]
            if sym.endswith(".SZ"):
                return "SZ" + sym[:-3]
            if sym.endswith(".BJ"):
                return "BJ" + sym[:-3]
            return sym

        def tiny_call(sym: str = symbol) -> Any:
            tiny_id = tiny_id_of(sym)
            if kind == "equity_daily":
                # 2026-12-21 实测修正：股票工具 Cycle 枚举是「日线/周线/月线」，
                # 此前传 tslcode:cy_day() 属非法枚举，工具恒返 null——
                # 这是天软股票第三源零落行的根因。DataID 数组一次返回
                # 开高低收/量/额；EndT 用 46235 式序列日，两种日期形态实测均可。
                return call("http-service-tinysoft", "TS_Get_StockQuotes_Daily", {
                    "StockID": tiny_id,
                    "EndT": _tdate(end),
                    "Cycle": "日线",
                    "DataID": [1403003, 1403004, 1403005, 1403002, 1403006, 1403007],
                })
            return call("http-service-tinysoft", "TS_Get_IndexQuotes_Daily", {
                "StockID": tiny_id,
                "EndT": _tdate(end),
                "Cycle": "tslcode:cy_day()",
                "DataID": 1403002,
            })

        def mx_call(sym: str = symbol) -> Any:
            tool = step["tool"]
            word = "日线行情" if kind == "equity_daily" else "日行情"
            query = (
                f"{sym} {start.isoformat()}至{end.isoformat()} 的{word}，"
                "返回交易日、开盘价、最高价、最低价、收盘价、成交量、成交额"
            )
            return call(step["server"], tool, {"query": query})

        runners: list[tuple[str, Callable[[], Any]]] = []
        if source == "WIND":
            runners.append(("WIND", wind_call))
        elif source == "TINYSOFT":
            runners.append(("TINYSOFT", tiny_call))
        elif source == "MX":
            runners.append(("MX", mx_call))
        else:
            attempts.append({"source": source, "symbol": symbol, "ok": False, "reason": "未知源"})
            continue
        name, payload, tried = first_available(runners)
        for item in tried:
            item["symbol"] = symbol
        attempts.extend(tried)
        csv_text = payload_to_csv(payload, symbol, name or source) if name else ""
        if not csv_text:
            continue
        lines = [ln for ln in csv_text.splitlines() if ln.strip()]
        if not header_written:
            blocks.append(lines[0])
            header_written = True
        blocks.extend(lines[1:])
    if not blocks:
        return "", attempts
    return "\n".join(blocks) + "\n", attempts


def quote_csv_fallback(
    symbols: list[str],
    start: date,
    end: date,
    call: Callable[[str, str, dict], Any],
    *,
    available_servers: set[str] | None = None,
    kind: str = "index_daily",
) -> tuple[str, list[dict[str, Any]]]:
    """按源依次单独取数。返回第一个写出非空表的源，不跨源拼表。"""
    attempts: list[dict[str, Any]] = []
    for source in fallback_source_names(kind):
        text, tried = quote_csv_one_source(
            symbols, start, end, call,
            source=source, available_servers=available_servers, kind=kind,
        )
        attempts.extend(tried)
        if text:
            return text, attempts
    return "", attempts
