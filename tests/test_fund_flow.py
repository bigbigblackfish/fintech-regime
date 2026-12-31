"""个股资金流解析、分批与调度映射。不访问 MCP。"""
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))

from core.fund_flow import (  # noqa: E402
    canonical_code,
    code_index,
    incremental_window,
    parse_fund_flow_text,
    plan_batches,
)
from core.ingestion_gap import WATCHES, plan_fills  # noqa: E402
from core.mcp_scheduler import SCHEDULE_PIPELINE  # noqa: E402

SAMPLE = """
<!-- 匹配到的证券/行业：芯原股份(688521.SH) -->
已找到688521.SH资金流向数据

### 资金流向数据 fund_flow_daily

#### 数据:
| security_code | date | 小单净流入金额（单位：元） | 中单净流入金额（单位：元） | 大单净流入金额（单位：元） | 特大单净流入金额（单位：元） | 总净流入金额（单位：元） | 主力净流入（单位：元） |
| - | - | - | - | - | - | - | - |
| 688521.SH | 2026-09-30 | 249623138.0 | 560200755.0 | -146136076.0 | -663687817.0 | 0.0 | -809823893.0 |
| 600000.SH | 2026-10-01 | 1 | 2 | 3 | 4 | 0 | 7 |

共 2 行
"""


def test_parse_maps_suffix_back_to_stored_code_and_ignores_total():
    known = code_index(["688521"])
    rows = parse_fund_flow_text(SAMPLE, known, start=date(2026, 9, 30), end=date(2026, 9, 30))
    assert len(rows) == 1
    row = rows[0]
    assert row["security_code"] == "688521"
    assert row["trade_date"] == "2026-09-30"
    assert row["main_net_inflow"] == -809823893.0
    assert row["small_net"] == 249623138.0
    assert "总净流入" not in row
    assert canonical_code("688521.SH", known) == "688521"
    assert canonical_code("600000.SH", known) == ""


def test_sample_truncation_and_over_cap_are_rejected():
    known = code_index(["688521"])
    try:
        parse_fund_flow_text("展示前 10 行\n" + SAMPLE, known)
        raise AssertionError("样例截断应拒绝")
    except ValueError as exc:
        assert "样例" in str(exc)
    try:
        parse_fund_flow_text("共 10001 行\n" + SAMPLE, known)
        raise AssertionError("超限应拒绝")
    except ValueError as exc:
        assert "10001" in str(exc)


def test_window_and_batches_stay_inside_the_tracked_set():
    assert incremental_window(date(2026, 9, 30), date(2026, 10, 30)) == (
        date(2026, 10, 1),
        date(2026, 10, 30),
    )
    assert incremental_window(date(2026, 10, 30), date(2026, 10, 30)) is None
    try:
        incremental_window(None, date(2026, 10, 30))
        raise AssertionError("空池应拒绝")
    except ValueError as exc:
        assert "全市场" in str(exc)
    codes = [f"{i:06d}" for i in range(150)]
    batches = plan_batches(codes, date(2026, 10, 1), date(2026, 10, 30))
    assert batches
    assert sum(len(chunk) for chunk, _, _ in batches) == 150
    assert all(len(chunk) * ((stop - start).days + 1) <= 64 for chunk, start, stop in batches)
    one_day = plan_batches(codes, date(2026, 10, 30), date(2026, 10, 30))
    assert [len(chunk) for chunk, _, _ in one_day] == [64, 64, 22]


def test_schedule_and_gap_use_the_fund_flow_pipeline():
    assert SCHEDULE_PIPELINE["sch_fund_flow"] == "MCP_FUND_FLOW"
    watch = next(item for item in WATCHES if item["watch_id"] == "fund_flow")
    assert watch["auto"] is True
    assert watch["pipeline"] == "MCP_FUND_FLOW"
    plans = plan_fills([{
        "watch_id": "fund_flow",
        "stale": True,
        "auto": True,
        "pipeline": "MCP_FUND_FLOW",
        "schedule_id": "sch_fund_flow",
        "reason": "落后",
    }], set())
    assert [item["pipeline"] for item in plans] == ["MCP_FUND_FLOW"]
