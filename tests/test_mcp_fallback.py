"""降级与基础数据清单的纯逻辑。"""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages"))

from core.base_catalog import (
    build_catalog,
    coverage_is_complete,
    describe_coverage,
    format_coverage_report,
    freshness,
)
from core.mcp_fallback import (
    first_available,
    is_empty_payload,
    mx_kline_rows,
    mx_kline_rows_multi,
    mx_kline_to_csv,
    mx_number,
    payload_to_csv,
    quote_csv_fallback,
    quote_csv_mx_batch,
    quote_csv_one_source,
    symbols_not_reaching,
    wind_kline_to_csv,
)
from core.mcp_http_client import parse_rpc_response


class _Resp:
    def __init__(self, headers, text):
        self.headers = headers
        self.text = text

    def json(self):
        raise AssertionError("事件流不应走 json()")


def test_parse_sse_rpc():
    body = parse_rpc_response(_Resp(
        {"content-type": "text/event-stream"},
        'event: message\ndata: {"jsonrpc":"2.0","result":{"ok":1}}\n',
    ))
    assert body["result"]["ok"] == 1


def test_empty_payload():
    assert is_empty_payload(None)
    assert is_empty_payload("null")
    assert is_empty_payload({"data": {"rows": []}, "error": None})
    assert not is_empty_payload({"data": {"rows": [["x"]]}, "error": None})


def test_first_available_skips_failure_and_empty():
    def boom():
        raise RuntimeError("down")

    name, payload, attempts = first_available([
        ("A", boom),
        ("B", lambda: {"data": {"rows": []}}),
        ("C", lambda: {"data": {"rows": [["2002-01-04"]]}}),
    ])
    assert name == "C"
    assert payload["data"]["rows"]
    assert [a["ok"] for a in attempts] == [False, False, True]


def test_wind_csv_uses_match_as_close():
    text = wind_kline_to_csv({
        "data": {
            "columns": [
                {"name": "TIME"}, {"name": "OPEN"}, {"name": "MATCH"},
                {"name": "HIGH"}, {"name": "LOW"},
            ],
            "rows": [["2002-01-04T00:00:00.000+02:00", "1316.46", "1316.46", "1316.46", "1316.46"]],
        }
    }, "000300.SH")
    assert "000300.SH,000300.SH,2002-01-04,1316.46,1316.46,1316.46,1316.46" in text
    assert text.strip().endswith("WIND")


def test_tinysoft_payload_to_csv():
    """2026-12-21 实测形态：DataID 数组返回 截止日/开高低收/量(股)/额。"""
    payload = [{
        "代码": "SZ000001", "截止日": "2026-12-18",
        "开盘价": 11.75, "最高价": 11.8, "最低价": 11.7, "收盘价": 11.7,
        "成交量": 144301838.0, "成交金额": 1694908656.06,
    }]
    text = payload_to_csv(payload, "000001.SZ", "TINYSOFT")
    lines = [ln for ln in text.strip().splitlines() if ln.strip()]
    assert lines[0].startswith("security_abbr")
    assert "000001.SZ,2026-12-18,11.75,11.8,11.7,11.7" in lines[1]
    assert lines[1].endswith("TINYSOFT")
    # 缺收盘价/日期的脏行被丢弃，不造数
    assert payload_to_csv([{"代码": "SZ000001"}], "000001.SZ", "TINYSOFT") == ""
    assert payload_to_csv(None, "000001.SZ", "TINYSOFT") == ""


# ── 妙想 MX：数值单位换算 ──────────────────────────────────────────────────
def test_mx_number_units():
    assert mx_number("33.57元") == "33.57"
    assert mx_number("44元") == "44"
    assert mx_number("2.135亿股") == "213500000"
    assert mx_number("672.3万股") == "6723000"
    assert mx_number("25.82亿") == "2582000000"
    assert mx_number("18.79亿") == "1879000000"
    assert mx_number("2.11亿手") == "21100000000"
    assert mx_number("1.24%") == "1.24"
    assert mx_number("") == ""
    assert mx_number("--") == ""
    assert mx_number("停牌") == ""


# ── 妙想 MX：单标的日行情解析（响应形态取自 2026-11-22 网关实测）──────────
_MX_PAYLOAD = {
    "data": [
        {
            "columns": ["平安银行(000001.SZ)", "2026-11-20(日)", "2026-11-19(日)", "2026-11-18(日)"],
            "items": [
                ["成交量", "2.135亿股", "1.555亿股", "1.362亿股"],
                ["最低价", "11.91元", "11.95元", "12.03元"],
                ["最高价", "12.25元", "12.26元", "12.31元"],
                ["开盘价", "11.99元", "12.2元", "12.24元"],
                ["收盘价", "12.22元", "12.04元", "12.2元"],
                ["成交额", "25.82亿", "18.79亿", "16.61亿"],
            ],
        },
        {  # 区间涨跌块：无收盘价指标行，应被跳过
            "columns": ["平安银行(000001.SZ)", "2026-11-20", "2026-11-19"],
            "items": [["区间涨跌幅", "1.495%", "-1.311%"]],
        },
    ]
}


def test_mx_kline_rows_prefers_requested_code():
    rows = mx_kline_rows(_MX_PAYLOAD, "000001.SZ")
    assert len(rows) == 3
    first = rows[0]
    # security_code 用请求代码，不信妙想的名称映射（实测 000300.SH 被映射成 399300.SZ）
    assert first["security_code"] == "000001.SZ"
    assert first["security_abbr"] == "平安银行"
    assert first["date"] == "2026-11-20"
    assert first["收盘价"] == "12.22"
    assert first["开盘价"] == "11.99"
    assert first["成交量"] == "213500000"
    assert first["成交额"] == "2582000000"
    assert first["source"] == "MX"
    # 日期升序无关紧要，但昨收/涨跌留空
    assert first["昨收价"] == ""


def test_mx_kline_to_csv_shape():
    text = mx_kline_to_csv(_MX_PAYLOAD, "000001.SZ")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    assert lines[0].startswith("security_abbr")
    assert lines[1].startswith("平安银行,000001.SZ,2026-11-20")
    assert lines[1].endswith(",MX")


def test_mx_empty_payload_gives_no_rows():
    assert mx_kline_rows({"data": []}, "000001.SZ") == []
    assert mx_kline_rows(None, "000001.SZ") == []
    assert mx_kline_rows({"data": [{"columns": [], "items": []}]}, "000001.SZ") == []


def test_one_source_mx_builds_csv():
    def call(server, tool, arguments):
        assert server == "mx-ds-mcp"
        assert tool == "mx_ashare_finance_data"
        assert "000001.SZ" in arguments["query"]
        assert "2026-11-16" in arguments["query"]
        return _MX_PAYLOAD

    text, attempts = quote_csv_one_source(
        ["000001.SZ"], date(2026, 11, 16), date(2026, 11, 20), call,
        source="MX", available_servers={"mx-ds-mcp"}, kind="equity_daily",
    )
    assert "平安银行,000001.SZ,2026-11-20" in text
    assert text.strip().endswith("MX")
    assert all(a["ok"] for a in attempts)


def test_mx_adapter_normalizer_and_arguments():
    from core.quote_adapters import NORMALIZERS, adapter_arguments

    result = NORMALIZERS["mx_ashare_daily"](_MX_PAYLOAD, "000001.SZ")
    assert result.ok
    assert result.rows[0]["成交量"] == "213500000"

    args = adapter_arguments("mx_ashare_daily", "000001.SZ", date(2026, 11, 16), date(2026, 11, 20))
    assert args["query"].startswith("000001.SZ 2026-11-16至2026-11-20 的日线行情")
    assert "收盘价" in args["query"]

    empty = NORMALIZERS["mx_ashare_daily"]({"data": []}, "000001.SZ")
    assert empty.status == "空结果"


# ── 妙想 MX：批量两形态 + 掉标补漏 ─────────────────────────────────────────
def _mx_block(code: str, name: str) -> dict:
    return {
        "columns": [f"{name}({code})", "2026-11-20(日)", "2026-11-19(日)"],
        "items": [
            ["收盘价", "12.22元", "12.04元"],
            ["开盘价", "11.99元", "12.2元"],
            ["成交量", "2.135亿股", "1.555亿股"],
        ],
    }


def test_mx_rows_multi_collects_all_stock_blocks():
    payload = {"data": [
        _mx_block("000001.SZ", "平安银行"),
        {"columns": ["平安银行(000001.SZ)", "2026-11-20"], "items": [["区间涨跌幅", "1.5%"]]},
        _mx_block("600519.SH", "贵州茅台"),
    ]}
    rows = mx_kline_rows_multi(payload)
    codes = {row["security_code"] for row in rows}
    assert codes == {"000001.SZ", "600519.SH"}
    by = {(r["security_code"], r["date"]): r for r in rows}
    assert by[("000001.SZ", "2026-11-20")]["成交量"] == "213500000"
    assert by[("000001.SZ", "2026-11-19")]["成交量"] == "155500000"
    assert by[("600519.SH", "2026-11-20")]["收盘价"] == "12.22"


def test_mx_rows_multi_handles_metric_table_shape():
    payload = {"data": [{
        "columns": ["收盘价", "2026-11-20(日)", "2026-11-19(日)"],
        "items": [
            ["平安银行(000001.SZ)", "12.22元", "12.04元"],
            ["万科A(000002.SZ)", "2.82元", "2.92元"],
        ],
    }]}
    rows = mx_kline_rows_multi(payload)
    assert {(r["security_code"], r["date"], r["收盘价"]) for r in rows} == {
        ("000001.SZ", "2026-11-20", "12.22"),
        ("000001.SZ", "2026-11-19", "12.04"),
        ("000002.SZ", "2026-11-20", "2.82"),
        ("000002.SZ", "2026-11-19", "2.92"),
    }
    # 专查形态没有 OHLC/量额：以收盘价兜底，量额留空
    first = rows[0]
    assert first["开盘价"] == first["收盘价"]
    assert first["成交量"] == ""


def test_mx_batch_fills_dropout_with_single_query():
    """批量掉标 → 单查补回 → CSV 全量；attempts 记录补漏路径。"""
    calls = []

    def call(server, tool, arguments):
        assert server == "mx-ds-mcp"
        query = arguments["query"]
        calls.append(query)
        if "返回股票代码" in query:  # 批量查询独有措辞
            return {"data": [_mx_block("000001.SZ", "平安银行")]}  # 掉了 000002.SZ
        if query.startswith("000002.SZ"):
            return {"data": [_mx_block("000002.SZ", "万科A")]}
        raise AssertionError(query[:60])

    text, attempts = quote_csv_mx_batch(
        ["000001.SZ", "000002.SZ"], date(2026, 11, 19), date(2026, 11, 20), call,
    )
    assert "平安银行,000001.SZ,2026-11-20" in text
    assert "万科A,000002.SZ,2026-11-20" in text
    modes = [a["mode"] for a in attempts]
    assert "batch" in modes
    assert any(m.startswith("single-r1") for m in modes)
    assert all(a["ok"] for a in attempts)
    assert len(calls) == 2  # 一批 + 一单


def test_mx_batch_retry_round_two_for_intermittent_symbol():
    """间歇性失败：单查两轮都没回（或回了别的标的），记录失败且不落错数据。"""
    state = {"single": 0}

    def call(server, tool, arguments):
        query = arguments["query"]
        if "返回股票代码" in query:
            return {"data": []}  # 批量空：全部进单查
        state["single"] += 1
        if query.startswith("000002.SZ") and state["single"] < 3:
            return {"data": []}  # 前两次空（r1 一次 + r2 之前一次）
        # 000002.SZ 的 r2 返回的是 000001 的块：严格代码匹配必须拒收
        return {"data": [_mx_block("000001.SZ", "平安银行")]}

    text, attempts = quote_csv_mx_batch(
        ["000001.SZ", "000002.SZ"], date(2026, 11, 19), date(2026, 11, 20), call,
    )
    assert "平安银行,000001.SZ,2026-11-20" in text
    # 000002.SZ 两轮都没补回：按代码不在 CSV，attempts 有失败记录
    assert "000002.SZ,2026-11-20" not in text.replace("万科A,", "")
    assert any(
        not a["ok"] and a.get("symbol") == "000002.SZ" for a in attempts
    )


def test_mx_batch_total_failure_returns_empty():
    def call(server, tool, arguments):
        raise RuntimeError("mx down")

    text, attempts = quote_csv_mx_batch(
        ["000001.SZ"], date(2026, 11, 19), date(2026, 11, 20), call,
    )
    assert text == ""
    assert attempts and all(not a["ok"] for a in attempts)


def test_quote_fallback_uses_second_source():
    def call(server, tool, arguments):
        if server == "wind-index":
            raise RuntimeError("index miss")
        if server == "wind-stock":
            return {"data": {"rows": []}}
        if "tinysoft" in server:
            return None
        raise AssertionError(server)

    text, attempts = quote_csv_fallback(
        ["000300.SH"], date(2002, 1, 4), date(2002, 1, 4), call,
        available_servers={"wind-index", "wind-stock", "http-service-tinysoft"},
    )
    assert text == ""
    assert any(a["source"] == "WIND" and not a["ok"] for a in attempts)


def test_catalog_marks_static_and_lag():
    body = build_catalog(
        [{
            "asset_type": "EQUITY", "source": "SQLITE_QUOTATION",
            "rows": 10, "symbols": 2, "earliest": "2021-01-04", "latest": "2026-10-08",
        }],
        [{"key": "asset_price", "rows": 3, "symbols": 1, "earliest": "2002-01-04", "latest": "2026-04-30"}],
        [],
        asof=date(2026, 10, 28),
        loaded_servers=["wind-index"],
    )
    equity = next(i for i in body["items"] if i["name"] == "个股日线")
    assert equity["status"] == "落后20天"
    assert equity["primary_source"] == "SQLITE_QUOTATION"
    assert equity["fallback"][0].startswith("GANGTISE")
    assert "个股日 K" in (equity.get("fallback_desc") or "")
    assert equity["action"]["pipeline"] == "MCP_UNIVERSE"
    assert equity["action"]["schedule_id"] == "sch_market_bar"
    price = next(i for i in body["items"] if i["name"] == "价格与收益率")
    assert price["status"] == "静态备查"
    assert price["primary_source"] == "GYZQ"
    assert price["action"] is None
    assert freshness(date(2026, 10, 27), date(2026, 10, 28)) == "已更新"


def test_partial_coverage_is_not_marked_complete():
    body = build_catalog(
        [{
            "asset_type": "EQUITY", "source": "GANGTISE",
            "rows": 4599, "symbols": 329, "earliest": "2026-10-09", "latest": "2026-10-28",
        }, {
            "asset_type": "INDEX", "source": "GANGTISE",
            "rows": 170, "symbols": 170, "earliest": "2026-10-09", "latest": "2026-10-09",
        }],
        [],
        [],
        asof=date(2026, 10, 29),
        loaded_servers=["wind-stock"],
        coverage={
            "EQUITY": {
                "current": 329, "total": 6074, "latest": "2026-10-28",
                "note": "5305 只到 2026-10-08；329 只到 2026-10-28",
            },
            "INDEX": {
                "current": 0, "total": 170, "latest": "2026-10-09",
                "note": "170 只到 2026-10-09",
            },
        },
    )
    equity = next(i for i in body["items"] if i["name"] == "个股日线")
    index = next(i for i in body["items"] if i["name"] == "指数日线")
    assert equity["status"] == "部分更新 329/6074"
    assert equity["symbols"] == 6074
    assert "5305 只到 2026-10-08" in equity["note"]
    assert index["status"] == "落后20天 0/170"
    body_static = build_catalog(
        [], [], [], asof=date(2026, 10, 29), loaded_servers=[],
        coverage={"EQUITY": {"current": 10, "total": 10, "inactive": 5, "latest": "2026-10-29"}},
    )
    static = next(i for i in body_static["items"] if i["name"] == "退市/停更行情")
    assert static["status"] == "静态备查"
    assert static["symbols"] == 5
    assert static["action"] is None
    assert describe_coverage(6074, 6074, latest="2026-10-28", asof=date(2026, 10, 29)) == "已更新 6074/6074"
    report = format_coverage_report(
        {
            "EQUITY": {"current": 329, "total": 5945, "inactive": 129},
            "INDEX": {"current": 0, "total": 170},
        },
        date(2026, 10, 28),
    )
    assert "跟踪 5945 只" in report
    assert "未完成 5616 只" in report
    assert "另有 129 只退市/停更" in report
    assert "未完成 170 只" in report
    assert coverage_is_complete({"EQUITY": {"current": 329, "total": 6074}}) is False
    assert coverage_is_complete({
        "EQUITY": {"current": 2, "total": 2},
        "INDEX": {"current": 1, "total": 1},
    }) is True


def test_equity_fallback_uses_stock_source():
    seen = []

    def call(server, tool, arguments):
        seen.append(tool)
        if tool == "get_stock_kline":
            return {"data": {
                "columns": [{"name": "TIME"}, {"name": "MATCH"}],
                "rows": [["2026-10-28", "10"]],
            }}
        raise AssertionError(tool)

    text, _attempts = quote_csv_fallback(
        ["600000.SH"], date(2026, 10, 9), date(2026, 10, 28), call,
        available_servers={"wind-stock", "http-service-tinysoft"},
        kind="equity_daily",
    )
    assert "600000.SH,600000.SH,2026-10-28" in text
    assert text.strip().endswith("WIND")
    assert "get_index_kline" not in seen


def test_one_source_does_not_call_other_sources():
    seen = []

    def call(server, tool, arguments):
        seen.append(server)
        if server == "wind-stock":
            return {"data": {
                "columns": [{"name": "TIME"}, {"name": "MATCH"}],
                "rows": [["2026-10-28", "10"]],
            }}
        raise AssertionError(server)

    text, _attempts = quote_csv_one_source(
        ["600000.SH"], date(2026, 10, 9), date(2026, 10, 28), call,
        source="WIND",
        available_servers={"wind-stock", "http-service-tinysoft"},
        kind="equity_daily",
    )
    assert text.strip().endswith("WIND")
    assert seen == ["wind-stock"]
    assert "http-service-tinysoft" not in seen


def test_symbols_not_reaching_lists_short_codes():
    text = "security_code,date\n600000.SH,2026-10-28\n000001.SZ,2026-10-08\n"
    assert symbols_not_reaching(
        ["600000.SH", "000001.SZ", "000002.SZ"], text, date(2026, 10, 28),
    ) == ["000001.SZ", "000002.SZ"]
