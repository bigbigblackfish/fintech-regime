"""统一接入适配器。

数据源先映射成统一模型，再由写入函数落到贴源表。
行情共用 Bar，公告、财报、研报原文用 DocumentRecord。
"""
from __future__ import annotations

import math
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any, Optional

from .asset_code import parse_asset_code
from .udm import Bar, DataClass, DocumentRecord, DocType

VALUE_KIND = {
    "EQUITY": "PRICE",
    "INDEX": "PRICE",
    "FUND": "PRICE",
    "FUTURE": "PRICE",
    "BOND": "YIELD",
    "COMMODITY": "LEVEL",
    "FX": "LEVEL",
}

CROSS_ASSET = {"BOND", "COMMODITY", "FX"}


def value_kind(asset_type: str) -> str:
    code = parse_asset_code(asset_type)
    return VALUE_KIND[code]


def _as_date(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value).strip()[:10])


def _as_dt(value: Any, fallback: date) -> datetime:
    if value is None or value == "":
        return datetime.combine(fallback, time(15, 0))
    if isinstance(value, datetime):
        return value.replace(tzinfo=None) if value.tzinfo else value
    if isinstance(value, date):
        return datetime.combine(value, time(15, 0))
    text = str(value).strip().replace("T", " ")
    if len(text) <= 10:
        return datetime.combine(date.fromisoformat(text[:10]), time(15, 0))
    return datetime.fromisoformat(text[:19])


def _missing(value: Any) -> bool:
    if value is None or value == "":
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    return False


def _dec(value: Any, label: str) -> Decimal:
    if _missing(value):
        raise ValueError(f"{label}为空")
    number = Decimal(str(value))
    if not number.is_finite():
        raise ValueError(f"{label}不是有限数")
    return number


def _opt_dec(value: Any) -> Optional[Decimal]:
    if _missing(value):
        return None
    number = Decimal(str(value))
    if not number.is_finite():
        raise ValueError("数值不是有限数")
    return number


def quote_row_to_bar(row: dict) -> Bar:
    """股票、指数日频。资产码只能是标准码。"""
    trade = _as_date(row["trade_date"] if "trade_date" in row else row["date"])
    asset = parse_asset_code(str(row.get("asset_type") or row.get("asset_class") or ""))
    return Bar(
        symbol=str(row["symbol"]).strip(),
        asset_class=asset,
        trade_date=trade,
        open=_dec(row.get("open"), "开盘"),
        high=_dec(row.get("high"), "最高"),
        low=_dec(row.get("low"), "最低"),
        close=_dec(row.get("close"), "收盘"),
        volume=_opt_dec(row.get("volume")),
        source=str(row.get("source") or "GANGTISE"),
        available_at=_as_dt(row.get("available_at"), trade),
        data_class=DataClass(str(row.get("data_class") or "PUBLIC")),
        quality_flags=int(row.get("quality_flags") or 0),
    )


def crossasset_row_to_bar(row: dict) -> Bar:
    """债券、商品、汇率。收盘列是指标水平：债券为收益率，不是价格回报。"""
    code = str(row.get("indicator_code") or "").strip()
    if not code.isdigit():
        raise ValueError(f"指标代码不是数字，拒绝入库: {code}")
    asset = parse_asset_code(str(row.get("asset_class") or row.get("asset_type") or ""))
    if asset not in CROSS_ASSET:
        raise ValueError(f"跨资产加载只接受债券、商品、汇率标准码，拒绝: {asset}")
    trade = _as_date(row["trade_date"])
    level = _dec(row.get("value", row.get("close")), "指标水平")
    return Bar(
        symbol=f"JY:{code}",
        asset_class=asset,
        trade_date=trade,
        open=level,
        high=level,
        low=level,
        close=level,
        volume=Decimal(0),
        source=str(row.get("source") or "JY_MACROINDUSTRYDATA"),
        available_at=_as_dt(row.get("available_at"), trade),
        data_class=DataClass.PUBLIC,
        quality_flags=0,
    )


def document_row_to_record(row: dict) -> DocumentRecord:
    event = _as_dt(row.get("event_time"), date.today())
    return DocumentRecord(
        doc_id=str(row["doc_id"]).strip(),
        doc_type=DocType(str(row["doc_type"])),
        title=str(row.get("title") or "").strip(),
        excerpt=str(row.get("excerpt") or ""),
        symbol=(str(row["symbol"]).strip() if row.get("symbol") else None),
        event_time=event,
        available_at=_as_dt(row.get("available_at"), event.date()),
        bucket=str(row["bucket"]),
        object_key=str(row["object_key"]),
        byte_size=int(row.get("byte_size") or 0),
        content_type=str(row["content_type"]),
        source_tool=str(row["source_tool"]),
        source_name=str(row.get("source_name") or ""),
        source_file_id=str(row.get("source_file_id") or row["doc_id"]),
        data_class=DataClass(str(row.get("data_class") or "PUBLIC")),
    )


def bar_ods_row(bar: Bar, **extra: Any) -> dict:
    """统一模型落到贴源行情列。调用方只补充成交额、复权方式、血缘键。"""
    trade = bar.trade_date.isoformat()
    avail = bar.available_at
    if avail.tzinfo is not None:
        avail = avail.replace(tzinfo=None)
    return {
        "symbol": bar.symbol,
        "trade_date": trade,
        "open": float(bar.open if bar.open is not None else bar.close),
        "high": float(bar.high if bar.high is not None else bar.close),
        "low": float(bar.low if bar.low is not None else bar.close),
        "close": float(bar.close),
        "volume": float(bar.volume or 0),
        "amount": float(extra.get("amount") or 0),
        "turnover_rate": float(extra.get("turnover_rate") or 0),
        "adj_factor": float(extra.get("adj_factor") or 1),
        "available_at": avail.strftime("%Y-%m-%d %H:%M:%S"),
        "source": bar.source,
        "data_class": bar.data_class.value,
        "quality_flags": int(bar.quality_flags),
        "is_real": 1,
        "asset_type": bar.asset_class.value,
        "adj_mode": str(extra.get("adj_mode") or "raw"),
        "lineage_key": str(extra.get("lineage_key") or f"{bar.source}:{bar.symbol}"),
        "value_kind": value_kind(bar.asset_class.value),
    }
