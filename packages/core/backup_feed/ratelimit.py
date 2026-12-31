"""限流熔断状态机。

实测结论（docs/16 §1.4）：东财 567 = 限流，000 / RemoteDisconnected = 被断连，
冷却约 60 秒部分恢复。关键规则：OPEN 状态下不重试同源，直接由路由切下一备源。
"""
from __future__ import annotations

import time
from typing import Callable

CLOSED = "CLOSED"          # 正常
OPEN = "OPEN"              # 熔断：冷却时间内拒绝同源请求
HALF_OPEN = "HALF_OPEN"    # 冷却期满，放一次试探请求


def is_rate_limit_signal(status: int) -> bool:
    """HTTP 567 是东财限流信号，不是接口错误；0 是连接被断。两者都应切源而非重试。"""
    return status == 567 or status == 0


class CircuitOpenError(Exception):
    """熔断打开时同源请求被拒绝。调用方应改用下一备源。"""


class CircuitBreaker:
    """每个源一个实例。clock 可注入，单测不需要真实等待。"""

    def __init__(self, *, cooldown: float = 60.0, clock: Callable[[], float] = time.monotonic):
        self.cooldown = cooldown
        self._clock = clock
        self._state = CLOSED
        self._opened_at: float | None = None
        self.last_reason = ""

    @property
    def state(self) -> str:
        return self._state

    def allow(self) -> bool:
        """OPEN 且冷却期满 → HALF_OPEN 放行一次试探；OPEN 未期满 → 拒绝。"""
        if self._state == OPEN:
            elapsed = self._clock() - (self._opened_at or 0.0)
            if elapsed >= self.cooldown:
                self._state = HALF_OPEN
                return True
            return False
        return True

    def record_success(self) -> None:
        self._state = CLOSED
        self._opened_at = None
        self.last_reason = ""

    def record_failure(self, reason: str = "") -> None:
        self._state = OPEN
        self._opened_at = self._clock()
        self.last_reason = reason

    def note_http_error(self, exc: "Exception") -> bool:
        """把 HttpError 分类反馈给熔断器。返回是否为限流/断连信号。"""
        status = getattr(exc, "status", None)
        if status is not None and is_rate_limit_signal(int(status)):
            self.record_failure(f"HTTP {status}")
            return True
        if status is not None and int(status) >= 500:
            self.record_failure(f"HTTP {status}")
            return True
        return False