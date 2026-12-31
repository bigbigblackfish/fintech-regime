"""公开市况概览（原一屏看板）组装。不连库。"""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages"))

from core.lite_board import assemble_lite_board, merge_prefer_official  # noqa: E402
from core.mcp_scheduler import SCHEDULE_PIPELINE, SCHEDULE_SCENARIO  # noqa: E402


def _bars(pairs):
    return [{"d": day, "c": close} for day, close in pairs]


def _bundle():
    return {
        "hs300_official": _bars([("2026-10-09", 4317.25), ("2026-10-10", 4300.0)]),
        "hs300_lite": _bars([("2026-10-10", 9999.0), ("2026-10-12", 4320.0)]),
        "pe": {"trade_date": "2026-10-10", "pe": 13.14, "pe_percentile": 0.32},
        "dtwexbgs": _bars([(f"2026-06-{day:02d}", 120 + day * 0.1) for day in range(1, 28)]),
        "dxy": {"d": "2026-10-13", "c": 104.2},
        "usdcny": {"d": "2026-10-13", "c": 7.10},
        "usdjpy": {"d": "2026-10-13", "c": 149.2},
        "cn10y": _bars([("2026-10-09", 1.80), ("2026-10-10", 1.70), ("2026-10-12", 1.90)]),
        "cn2y": _bars([("2026-10-10", 1.40), ("2026-10-13", 1.10)]),
        "us10y": _bars([("2026-10-10", 4.10), ("2026-10-13", 4.50)]),
        "pmi": [
            {"d": "2026-08-31", "v": 49.8, "release": "2026-09-01"},
            {"d": "2026-09-30", "v": 50.1, "release": "2026-10-01"},
            {"d": "2026-10-31", "v": 80.0, "release": "2026-11-01"},
        ],
        "cpi": [{"d": "2026-08-31", "v": 0.8, "release": "2026-09-10"}],
        "ppi": [{"d": "2026-08-31", "v": 3.8, "release": "2026-09-10"}],
        "gc": _bars([("2026-10-09", 4000.0), ("2026-10-10", 4200.0)]),
        "cad": _bars([("2026-10-09", 12000.0), ("2026-10-11", 99999.0)]),
        "cl": _bars([("2026-10-10", 80.0)]),
    }


def test_merge_official_wins_same_day_and_lite_fills_gap():
    merged, origin = merge_prefer_official(
        _bars([("2026-10-10", 4300.0)]),
        _bars([("2026-10-10", 1.0), ("2026-10-12", 4320.0)]),
    )
    assert [(row["d"], row["c"]) for row in merged] == [
        ("2026-10-10", 4300.0),
        ("2026-10-12", 4320.0),
    ]
    assert origin == "lite"


def test_board_rules():
    board = assemble_lite_board(_bundle(), today=date(2026, 10, 13))
    assert board["quote_date"] == "2026-10-12"
    assert board["status"] == "OK"
    modules = {row["id"]: row for row in board["modules"]}
    assert [row["id"] for row in board["modules"]] == [
        "equity", "fx", "bond", "macro", "commodity", "erp",
    ]
    assert modules["equity"]["big"] == "4320.00"
    assert "公开序列补上" in modules["equity"]["detail"]
    # 10Y-2Y 取同日 2026-10-10：1.70-1.40，不用各自最新日硬减
    assert any(chip["text"].startswith("10Y−2Y +30bp") for chip in modules["bond"]["chips"])
    assert any(chip["text"].startswith("中美10Y -240bp") for chip in modules["bond"]["chips"])
    # 未发布的 10 月 PMI 不进入展示
    assert modules["macro"]["big"] == "50.1"
    assert "80" not in modules["macro"]["detail"]
    # 铜金比只用同日：10-09 的 12000/4000，10-11 的铜没有同日金
    assert modules["commodity"]["big"] == "3.000"
    # ERP：100/13.14 - 不晚于 2026-10-10 的中债，不用 10-12 的 1.90
    assert modules["erp"]["big"] == "5.91"
    assert "2026-10-10" in modules["erp"]["detail"]


def test_missing_pe_leaves_erp_empty():
    bundle = _bundle()
    bundle["pe"] = None
    board = assemble_lite_board(bundle, today=date(2026, 10, 13))
    erp = {row["id"]: row for row in board["modules"]}["erp"]
    assert erp["big"] == "—"
    assert "尚未入库" in erp["detail"]
    assert board["status"] == "PARTIAL"


def test_lite_schedules_do_not_depend_on_market_bar_pipeline():
    assert SCHEDULE_PIPELINE["sch_lite_board_am"] == "LITE_BOARD"
    assert SCHEDULE_PIPELINE["sch_lite_board_pm"] == "LITE_BOARD"
    assert SCHEDULE_SCENARIO["sch_lite_board_am"] is None
    assert SCHEDULE_SCENARIO["sch_lite_board_pm"] is None
