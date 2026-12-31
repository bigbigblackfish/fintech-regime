"""资产编码规则。

入库和模型只使用这里的标准码。中文名称只用于展示，不写入 asset_type。
日频行情共用 ods.market_bar，不按资产类型拆表。
基金、期货允许出现在编码里，没有数据时不建空表。
"""
from __future__ import annotations

from enum import Enum


class AssetCode(str, Enum):
    EQUITY = "EQUITY"
    INDEX = "INDEX"
    FUND = "FUND"
    BOND = "BOND"
    COMMODITY = "COMMODITY"
    FX = "FX"
    FUTURE = "FUTURE"


ASSET_LABELS: dict[str, str] = {
    "EQUITY": "股票",
    "INDEX": "指数",
    "FUND": "基金",
    "BOND": "债券",
    "COMMODITY": "商品",
    "FX": "汇率",
    "FUTURE": "期货",
}

_BY_LABEL = {label: code for code, label in ASSET_LABELS.items()}


def parse_asset_code(value: str) -> str:
    """把标准码或中文名收成标准码。无法识别则拒绝，避免把新口径写进库。"""
    text = (value or "").strip()
    if text in ASSET_LABELS:
        return text
    if text in _BY_LABEL:
        return _BY_LABEL[text]
    raise ValueError(f"不是标准资产编码: {value}")
