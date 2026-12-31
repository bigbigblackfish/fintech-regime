"""
统一数据模型（UDM）—— 赛题任务一交付物「数据模型设计（统一数据模型 UDM）」。

所有服务只认 UDM，不认任何原始表结构。
新增数据源时，只要适配器输出能映射到 UDM，全链路无需改动。
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from .asset_code import AssetCode as AssetClass  # 标准码，取值与仓库 asset_type 相同


class DataClass(str, Enum):
    """与 packages.core.disclosure.DataClass 保持一致的取值。"""

    PUBLIC = "PUBLIC"
    INTERNAL = "INTERNAL"
    RESTRICTED = "RESTRICTED"


class Bar(BaseModel):
    """统一行情条。所有资产类别共用，靠 asset_class 区分字段语义。"""

    symbol: str
    asset_class: AssetClass
    trade_date: date
    open: Optional[Decimal] = None
    high: Optional[Decimal] = None
    low: Optional[Decimal] = None
    close: Decimal
    volume: Optional[Decimal] = None
    source: str
    # ★ 真实可得时刻，非统计期结束日——时点正确性的锚点
    available_at: datetime
    data_class: DataClass = DataClass.PUBLIC
    quality_flags: int = 0   # bit0 缺价 / bit1 重复 / bit2 越界 / bit3 迟到

    @field_validator("close")
    @classmethod
    def _positive_close(cls, v: Decimal) -> Decimal:
        if v <= 0:
            raise ValueError("收盘或指标水平必须为正")
        return v

    @model_validator(mode="after")
    def _available_not_before_trade(self):
        avail = self.available_at
        if avail.tzinfo is not None:
            avail = avail.replace(tzinfo=None)
        if avail.date() < self.trade_date:
            raise ValueError("可得时刻早于交易日")
        return self


class DocType(str, Enum):
    REPORT = "REPORT"
    ANNOUNCEMENT = "ANNOUNCEMENT"
    FILING = "FILING"


class DocumentRecord(BaseModel):
    """公告、财报、研报原文。不进入行情条。"""

    doc_id: str
    doc_type: DocType
    title: str
    excerpt: str = ""
    symbol: Optional[str] = None
    event_time: datetime
    available_at: datetime
    bucket: str
    object_key: str
    byte_size: int = Field(ge=0)
    content_type: str
    source_tool: str
    source_name: str = ""
    source_file_id: str
    data_class: DataClass = DataClass.PUBLIC

    @model_validator(mode="after")
    def _document_time(self):
        if not self.title.strip():
            raise ValueError("标题为空")
        event = self.event_time.replace(tzinfo=None) if self.event_time.tzinfo else self.event_time
        avail = self.available_at.replace(tzinfo=None) if self.available_at.tzinfo else self.available_at
        if avail < event:
            raise ValueError("可得时刻早于事件时间")
        return self


class MacroIndicator(BaseModel):
    """统一宏观指标。

    ★ available_at 是**发布时刻**，不是统计期。
      例：PMI_2024_02 的 available_at 是 2024-03-01 09:30，而非 2024-02-29。
      两者相差可达 15 天以上，是回测可信度的分水岭。
    """

    indicator_code: str
    period: str                    # 统计期 YYYY-MM
    value: Decimal
    unit: str
    revision: int = 0
    available_at: datetime         # ★ 真实发布时刻
    source: str
    data_class: DataClass = DataClass.PUBLIC


class Regime(str, Enum):
    """市场状态。编号 → 语义的映射由模型层负责，见 modeling/regime.py。"""

    BULL = "牛市"
    BEAR = "熊市"
    RANGE = "震荡"
    STRESS = "压力"


class RegimeVerdict(BaseModel):
    """一次市场状态判定 = 标签 + 置信度 + 归因 + 完整证据链。

    ★ 任何一次判定都可追溯到模型版本与数据截止时点，
      这是合规层可审计性的数据基础。
    """

    trade_date: date
    regime: Regime
    confidence: float = Field(ge=0, le=1, description="HMM 后验概率")
    margin_to_next: float = Field(description="与次高状态的概率差（区分度）")
    stability_days: int = Field(description="该状态已持续天数")
    changepoint_confirmed: bool = Field(
        description="PELT 变点检测是否独立确认")
    attributions: list[dict] = Field(default_factory=list)
    model_version: str = ""
    data_asof: Optional[date] = None
    compute_latency_ms: float = 0.0

    @property
    def evidence_chain(self) -> dict:
        """证据链：可审计、可解释、可复现。"""
        return {
            "verdict": self.regime.value,
            "confidence": round(self.confidence, 4),
            "top_drivers": [
                a.get("feature")
                for a in sorted(
                    self.attributions,
                    key=lambda x: -abs(x.get("contribution", 0))
                )[:5]
            ],
            "model": self.model_version,
            "data_asof": str(self.data_asof) if self.data_asof else None,
        }
