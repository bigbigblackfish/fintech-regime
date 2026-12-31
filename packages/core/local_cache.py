"""进程内短时缓存。对应赛题里的本地缓存职责，服务是 Python，不引入 Java 进程。"""
from __future__ import annotations

import time
from collections import OrderedDict
from threading import Lock


class LocalCache:
    def __init__(self, maxsize: int = 32, ttl_seconds: int = 30):
        self.maxsize = maxsize
        self.ttl = ttl_seconds
        self._data: OrderedDict[str, tuple[float, object]] = OrderedDict()
        self._lock = Lock()

    def get(self, key: str):
        now = time.monotonic()
        with self._lock:
            item = self._data.get(key)
            if item is None:
                return None
            expires, value = item
            if expires < now:
                self._data.pop(key, None)
                return None
            self._data.move_to_end(key)
            return value

    def set(self, key: str, value) -> None:
        now = time.monotonic()
        with self._lock:
            self._data[key] = (now + self.ttl, value)
            self._data.move_to_end(key)
            while len(self._data) > self.maxsize:
                self._data.popitem(last=False)
