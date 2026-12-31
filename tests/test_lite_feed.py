"""一屏公开源解析。不连网络。"""
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages"))

from core.lite_feed import (  # noqa: E402
    drop_open_cn_session,
    parse_danjuan_valuation,
    parse_fred_csv,
    parse_sina_bond,
    parse_sina_futures,
    parse_sina_hq,
    parse_tencent_kline,
    valuation_trade_date,
)

TZ = ZoneInfo("Asia/Shanghai")


def test_tencent_kline_close_is_second_field():
    text = """
    {"data":{"sh000300":{"day":[
      ["2026-10-09","4300.1","4317.25","4320","4290","100"],
      ["2026-10-10","4317","4300","4322","4295","90"]
    ]}}}
    """
    rows = parse_tencent_kline(text, "sh000300")
    assert rows[-1]["d"] == "2026-10-10"
    assert rows[-1]["c"] == 4300
    assert rows[-1]["o"] == 4317
    assert rows[0]["h"] == 4320


def test_fred_skips_missing_dots():
    text = "DATE,DGS10\n2026-10-08,4.1\n2026-10-09,.\n2026-10-10,4.05\n"
    rows = parse_fred_csv(text)
    assert [row["d"] for row in rows] == ["2026-10-08", "2026-10-10"]
    assert rows[-1]["c"] == 4.05


def test_sina_bond_takes_tail():
    data = ",".join(
        '{"d":"2024-01-%02d","c":"%s"}' % (day, day) for day in range(1, 10)
    )
    rows = parse_sina_bond('{"result":{"data":[' + data + "]}}", limit=3)
    assert len(rows) == 3
    assert rows[-1]["c"] == 9


def test_sina_futures_jsonp():
    text = 'var _x=([{"date":"2026-10-09","open":"100","high":"110","low":"90","close":"105"}]);'
    rows = parse_sina_futures(text)
    assert rows[0]["c"] == 105
    assert rows[0]["l"] == 90


def test_sina_snapshot_indexes():
    text = (
        'var hq_str_DINIW="22:00,104.2,0,0,104.0,0";\n'
        'var hq_str_fx_susdcny="22:00,7.101,0,0,0,0,0,0,7.080,0";\n'
        'var hq_str_fx_susdjpy="22:00,149.2,0,0,0,0,0,0,148.8,0";\n'
    )
    quotes = parse_sina_hq(text)
    assert quotes["DINIW"]["last"] == 104.2
    assert quotes["DINIW"]["prev"] == 104.0
    assert quotes["fx_susdcny"]["last"] == 7.101
    assert quotes["fx_susdcny"]["prev"] == 7.080
    assert quotes["fx_susdjpy"]["last"] == 149.2


def test_danjuan_keeps_source_yield_spelling():
    text = """
    {"data":{"pe":"13.14","pb":"1.4","pe_percentile":"0.32",
             "yeild":"2.5","bond_yeild":"1.7","ts":"2026-10-10"}}
    """
    parsed = parse_danjuan_valuation(text)
    assert parsed["pe"] == 13.14
    assert parsed["div_yield"] == 2.5
    assert parsed["bond_yield"] == 1.7
    assert valuation_trade_date(parsed["ts"], datetime(2026, 10, 13, tzinfo=TZ)).isoformat() == "2026-10-10"


def test_drop_open_session_before_close():
    rows = [{"d": "2026-10-12", "c": 1}, {"d": "2026-10-13", "c": 2}]
    noon = datetime(2026, 10, 13, 14, 15, tzinfo=TZ)
    kept = drop_open_cn_session(rows, noon)
    assert [row["d"] for row in kept] == ["2026-10-12"]
    closed = datetime(2026, 10, 13, 15, 5, tzinfo=TZ)
    assert len(drop_open_cn_session(rows, closed)) == 2
