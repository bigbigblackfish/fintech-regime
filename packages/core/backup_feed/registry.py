"""按资产类别的主备源路由（docs/17 §3.1 registry.py）。

规则：
- OPEN 熔断下不重试同源，直接切下一备源（docs/17 §3.4 的关键规则）；
- P1 只路由 EQUITY；指数与跨资产（债券/商品/汇率）的单位、复权与日历口径
  未验证，接入前先按 docs/17 §1.5 逐项确认，路由表不给他们开门。
"""
from __future__ import annotations

from typing import Optional, Sequence

from .base import AssetSpec, BackupSource
from .http import HttpClient
from .ratelimit import CircuitBreaker
from .sina import SinaKlineSource
from .tencent import TencentKlineSource

EQUITY_ORDER: tuple[str, ...] = ("tencent", "sina")


class AllSourcesFailed(Exception):
    """主备源全部失败。调用方应告警并留空，不静默。"""


class SourceRouter:
    def __init__(self, *, client: Optional[HttpClient] = None,
                 order: Sequence[str] = EQUITY_ORDER, cooldown: float = 60.0):
        self.client = client or HttpClient()
        self.order = tuple(order)
        self._sources: dict[str, BackupSource] = {
            "tencent": TencentKlineSource(client=self.client),
            "sina": SinaKlineSource(client=self.client),
        }
        self._breakers = {key: CircuitBreaker(cooldown=cooldown) for key in self.order}

    def fetch_bars(self, spec: AssetSpec) -> tuple[str, list[dict]]:
        """按顺序尝试各源。返回 (source_key, rows)。全失败时抛 AllSourcesFailed。"""
        errors: list[str] = []
        for key in self.order:
            source = self._sources.get(key)
            if source is None:
                errors.append(f"{key}: 未登记")
                continue
            breaker = self._breakers[key]
            if not breaker.allow():
                errors.append(f"{key}: 熔断 OPEN（{breaker.last_reason}），切下一源")
                continue
            try:
                rows = source.fetch(spec)
            except Exception as exc:  # noqa: BLE001 - 单源失败必须换源而不是中断
                noted = breaker.note_http_error(exc) if hasattr(exc, "status") else False
                errors.append(f"{key}: {'已熔断，' if noted else ''}{exc}")
                continue
            breaker.record_success()
            if rows:
                return key, rows
            errors.append(f"{key}: 区间内 0 行")
        raise AllSourcesFailed("; ".join(errors))

    def states(self) -> dict[str, str]:
        return {key: self._breakers[key].state for key in self.order}