"""股票日线适配器与取数链。夹具不访问外网。"""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages"))

from core.quote_adapters import (  # noqa: E402
    failure_status,
    normalize_gangtise,
    normalize_tinysoft,
    normalize_wind,
)
from core.source_chain import (  # noqa: E402
    ChainError,
    default_steps,
    enabled_daily,
    move_steps,
    run_chain,
    set_enabled,
)
from core.quote_adapters import QuoteResult  # noqa: E402


GANGTISE_MD = """
| security_abbr | security_code | date | 开盘价(前复权) | 最高价(前复权) | 最低价(前复权) | 收盘价(前复权) | 成交量 | 成交额 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 贵州茅台 | 600519.SH | 2026-11-05 | 1440 | 1460 | 1430 | 1452 | 1000 | 2000 |
"""

WIND = {
    "data": {
        "columns": [
            {"name": "TIME"}, {"name": "OPEN"}, {"name": "HIGH"},
            {"name": "LOW"}, {"name": "MATCH"}, {"name": "VOLUME"}, {"name": "TURNOVER"},
        ],
        "rows": [["2026-11-05", "1440", "1460", "1430", "1452", "1000", "2000"]],
    }
}


def test_gangtise_strips_adjust_suffix():
    result = normalize_gangtise(GANGTISE_MD, "600519.SH")
    assert result.status == "成功"
    assert result.rows[0]["收盘价"] == "1452"
    assert result.rows[0]["开盘价"] == "1440"
    assert result.rows[0]["成交量"] == "1000"
    assert result.rows[0]["source"] == "GANGTISE"


def test_wind_match_is_close():
    result = normalize_wind(WIND, "600519.SH")
    assert result.rows[0]["收盘价"] == "1452"
    assert result.rows[0]["成交量"] == "1000"
    assert result.rows[0]["source"] == "WIND"


def test_wind_rate_limit_is_not_a_parse_error():
    result = normalize_wind({"isError": True, "code": 429, "message": "短时间内异常调用次数过多"}, "600519.SH")
    assert result.status == "限流"
    assert result.rows == []


def test_tinysoft_empty_body_is_empty():
    assert normalize_tinysoft(None, "600519.SH").status == "空结果"
    assert normalize_tinysoft("", "600519.SH").status == "空结果"
    assert normalize_tinysoft({}, "600519.SH").status == "空结果"


def test_tinysoft_lots_become_shares():
    result = normalize_tinysoft([{
        "date": "2026-11-05",
        "开盘价": "1440",
        "最高价": "1460",
        "最低价": "1430",
        "收盘价": "1452",
        "成交量(手)": "10",
        "成交额": "2000",
    }], "600519.SH")
    assert result.status == "成功"
    assert result.rows[0]["成交量"] == "1000"


def test_tinysoft_real_payload_shape():
    """2026-12-21 实测：DataID 数组形态的行键是 截止日/成交量（股），不再换算。"""
    result = normalize_tinysoft([{
        "代码": "SZ000001", "截止日": "2026-12-18",
        "开盘价": 11.75, "最高价": 11.8, "最低价": 11.7, "收盘价": 11.7,
        "成交量": 144301838.0, "成交金额": 1694908656.06,
    }], "000001.SZ")
    assert result.status == "成功"
    row = result.rows[0]
    assert row["date"] == "2026-12-18"
    assert row["收盘价"] == "11.7"
    assert row["成交量"] == "144301838"


def test_failure_status_hides_detail_class():
    assert failure_status(TimeoutError("https://secret.example/timeout")) == "超时"
    assert failure_status(RuntimeError("429 短时间内异常调用")) == "限流"


def test_chain_skips_disabled_and_stops_after_hit():
    steps = default_steps()
    set_enabled(steps, "eq_wind", False)
    called = []

    def fetch(step):
        called.append(step["source_code"])
        if step["source_code"] == "GANGTISE":
            return QuoteResult(status="空结果")
        if step["source_code"] == "TINYSOFT":
            return QuoteResult([{"收盘价": "1", "date": "2026-11-05"}], "成功")
        raise AssertionError(step["source_code"])

    result, order = run_chain(steps, fetch)
    assert result.ok
    assert called == ["GANGTISE", "TINYSOFT"]
    assert "WIND" not in called
    assert order == called


def test_empty_registry_order_matches_code():
    codes = [step["source_code"] for step in enabled_daily(default_steps())]
    assert codes == ["GANGTISE", "WIND", "TINYSOFT", "MX"]


def test_cannot_disable_last_daily_source():
    steps = default_steps()
    set_enabled(steps, "eq_wind", False)
    set_enabled(steps, "eq_tinysoft", False)
    set_enabled(steps, "eq_mx", False)
    try:
        set_enabled(steps, "eq_gangtise", False)
    except ChainError as exc:
        assert "至少保留一个日常源" in str(exc)
    else:
        raise AssertionError("应拒绝停用最后一个日常源")


def test_archive_and_missing_impl_cannot_enable():
    steps = default_steps()
    steps.append({
        "adapter_id": "eq_sqlite",
        "impl_name": "sqlite_file",
        "role": "archive",
        "enabled": 0,
        "sort_no": 9,
        "source_code": "SQLITE_QUOTATION",
    })
    try:
        set_enabled(steps, "eq_sqlite", True)
    except ChainError as exc:
        assert "历史源" in str(exc)
    else:
        raise AssertionError("历史源不能启用")
    steps.append({
        "adapter_id": "eq_new",
        "impl_name": "not_registered",
        "role": "daily",
        "enabled": 0,
        "sort_no": 8,
        "source_code": "NEW",
    })
    try:
        set_enabled(steps, "eq_new", True)
    except ChainError as exc:
        assert "没有对应实现" in str(exc)
    else:
        raise AssertionError("缺实现不能启用")


def test_move_is_visible_on_next_read():
    steps = default_steps()
    moved = move_steps(steps, "eq_wind", "down")
    assert [step["source_code"] for step in moved] == ["GANGTISE", "TINYSOFT", "WIND", "MX"]
    assert [step["source_code"] for step in enabled_daily(moved)][1] == "TINYSOFT"
