"""统一源抽象与缺口规划。

对齐现有 mcp_registry.call_tool 的心智模型，但完全不 import 任何 mcp_* 模块，
保证与主链路零耦合（docs/17 G1）。
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

from .http import HttpClient


@dataclass(frozen=True)
class AssetSpec:
    """一次取数请求：库内标准代码 + 想要的日期区间。"""

    symbol: str                 # 标准代码，如 000001.SZ
    asset_type: str             # 标准资产码，如 EQUITY
    end: date                   # 区间终点（含）
    start: Optional[date] = None  # 区间起点（含）；None 表示只要 end 当天


@dataclass
class SourceHealth:
    ok: bool
    detail: str = ""


@dataclass
class BackupSource(ABC):
    """备源适配器。normalize 后的行统一为 dict：

    {trade_date: date, open, high, low, close, volume, amount}
    （数值已是库内单位：价格为元，volume 为股，amount 为元。金额缺源时为 0。）
    """

    key: str = ""
    client: HttpClient = field(default_factory=HttpClient)

    @abstractmethod
    def fetch(self, spec: AssetSpec) -> list[dict]:
        """返回归一化后的行情行，越界日期（区间外）的行已过滤。"""

    @abstractmethod
    def health(self) -> SourceHealth:
        """轻量探活，供熔断器与路由使用。"""


def plan_symbol_gaps(
    symbols: list[str],
    per_symbol_latest: dict[str, Optional[date]],
    trading_days: list[date],
    start: date,
    end: date,
) -> dict[str, list[date]]:
    """按「每个标的自己的最新交易日」规划缺口（docs/17 §1.5）。

    - 区间基准显式传入，不用数据集级 ALL 水位（会被指数撑高，见 docs/17 §1.5）；
    - trading_days 是「应有交易日」序列，来自深交所在线日历，
      不是库内 dim_calendar（停在 2026-09-30，不可作基准）；
    - 返回 {symbol: [待补交易日]}，缺口的下界取 max(start, 标的自身水位次日)。
    """
    window = sorted(d for d in trading_days if start <= d <= end)
    gaps: dict[str, list[date]] = {}
    for symbol in symbols:
        latest = per_symbol_latest.get(symbol)
        if latest is None:
            lo = start  # 主表一行都没有：全区间都算缺口
        else:
            from datetime import timedelta
            lo = max(start, latest + timedelta(days=1))
        gaps[symbol] = [d for d in window if d >= lo]
    return gaps