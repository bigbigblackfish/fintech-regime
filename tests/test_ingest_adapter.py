"""统一适配器。不连接数据库。"""
import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages"))

from core.adapters import (  # noqa: E402
    bar_ods_row,
    crossasset_row_to_bar,
    document_row_to_record,
    quote_row_to_bar,
    value_kind,
)


def test_crossasset_bond_is_yield_level():
    bar = crossasset_row_to_bar({
        "indicator_code": "600020005",
        "asset_class": "债券",
        "trade_date": "2026-09-30",
        "value": "1.45",
        "source": "JY_MACROINDUSTRYDATA",
    })
    row = bar_ods_row(bar, lineage_key="mcp:jy/macro:600020005")
    assert bar.symbol == "JY:600020005"
    assert bar.asset_class.value == "BOND"
    assert row["value_kind"] == "YIELD"
    assert row["close"] == pytest.approx(1.45)
    assert value_kind("FX") == "LEVEL"
    assert value_kind("EQUITY") == "PRICE"


def test_crossasset_rejects_non_digit_and_equity():
    with pytest.raises(ValueError, match="指标代码"):
        crossasset_row_to_bar({
            "indicator_code": "ABC",
            "asset_class": "BOND",
            "trade_date": "2026-09-30",
            "value": "1",
        })
    with pytest.raises(ValueError, match="债券、商品、汇率"):
        crossasset_row_to_bar({
            "indicator_code": "1",
            "asset_class": "EQUITY",
            "trade_date": "2026-09-30",
            "value": "1",
        })


def test_quote_rejects_non_positive_and_early_available():
    with pytest.raises(ValueError, match="必须为正"):
        quote_row_to_bar({
            "symbol": "600519.SH",
            "asset_type": "EQUITY",
            "trade_date": "2026-09-30",
            "open": 1, "high": 1, "low": 1, "close": 0,
        })
    with pytest.raises(ValueError, match="早于交易日"):
        quote_row_to_bar({
            "symbol": "000300.SH",
            "asset_type": "INDEX",
            "trade_date": "2026-09-30",
            "open": 1, "high": 1, "low": 1, "close": 1,
            "available_at": "2026-09-29 15:00:00",
        })


def test_index_quote_maps_to_price():
    bar = quote_row_to_bar({
        "symbol": "000300.SH",
        "asset_type": "INDEX",
        "trade_date": "2026-09-30",
        "open": 4000, "high": 4010, "low": 3990, "close": 4005,
        "volume": 10,
        "available_at": "2026-09-30 15:00:00",
    })
    row = bar_ods_row(bar, amount=100, adj_mode="qfq", lineage_key="mcp:gangtise/quote:000300.SH")
    assert row["asset_type"] == "INDEX"
    assert row["value_kind"] == "PRICE"
    assert row["adj_mode"] == "qfq"
    assert row["amount"] == 100


def test_document_rejects_empty_title_and_early_available():
    fields = {
        "doc_id": "ann-1",
        "doc_type": "ANNOUNCEMENT",
        "title": "半年报",
        "event_time": datetime(2026, 9, 15, 10, 0),
        "available_at": datetime(2026, 9, 15, 10, 0),
        "bucket": "regime-raw",
        "object_key": "announcement/a.pdf",
        "byte_size": 10,
        "content_type": "application/pdf",
        "source_tool": "announcement",
        "source_file_id": "1",
        "data_class": "PUBLIC",
    }
    doc = document_row_to_record(fields)
    assert doc.doc_type.value == "ANNOUNCEMENT"
    bad = dict(fields)
    bad["title"] = "  "
    with pytest.raises(ValueError, match="标题"):
        document_row_to_record(bad)
    early = dict(fields)
    early["available_at"] = datetime(2026, 9, 14, 10, 0)
    with pytest.raises(ValueError, match="早于事件"):
        document_row_to_record(early)
