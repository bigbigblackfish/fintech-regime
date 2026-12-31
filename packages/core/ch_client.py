"""
ClickHouse 客户端的容错封装。

★ 三个必须解决的问题（都是实际踩出来的，不是假想）：

1) 不能在模块层 `get_client()`：
   那种写法在**导入时**就建立连接，若 ClickHouse 比应用晚 2 秒就绪，
   导入抛异常 → 容器崩溃 → restart 循环 → 永远起不来。
   在「docker-compose 一键启动」这个赛题红线上，这种竞态是致命的。

2) 不能全局共享单个 client：
   `clickhouse_connect.Client` 底层是**一条 TCP 会话**，不是线程安全的。
   FastAPI 把同步端点（`def` 而非 `async def`）放在线程池里跑，
   两个请求并发进来就会撞上：
       "Attempt to execute concurrent queries within the same session.
        Please use a separate client instance per thread/process."
   这个坑的真实表现是 /ready 偶发返回 not_ready，行情接口偶发 500——
   间歇性故障最难查，必须从根上避免。

3) 连接数要有上界：
   直接用 thread-local 的话，uvicorn 线程池默认 40 个线程就可能开 40 条连接。
   这里用**有界空闲池**：借出→使用→归还，高峰期超过池大小时排队等待，
   不会把 ClickHouse 的连接数打爆。

解法：惰性连接 + 带退避的重试 + 有界池 + 降级返回，
     让 /health 与 /ready 能如实报告状态，而不是让整个服务死掉。
"""
from __future__ import annotations

import contextlib
import logging
import os
import threading
import time
from typing import Any

import clickhouse_connect

log = logging.getLogger("ch.client")


class ClickHouseUnavailable(RuntimeError):
    pass


class ResilientClickHouseClient:
    """惰性连接 + 重试 + 有界池的 ClickHouse 客户端代理。

    线程安全约定：本类的方法可被多线程并发调用；
    底层 client 一律通过 `_borrow()` 独占借出，用完归还。
    """

    def __init__(self, database: str, max_retries: int = 10, backoff: float = 2.0,
                 pool_size: int = 4):
        self._db = database
        self._max = max_retries
        self._backoff = backoff
        self._pool_size = max(1, pool_size)
        # 空闲 client 池
        self._idle: list[clickhouse_connect.Client] = []
        # 已创建总数（不含正在使用的），用于把连接数钉在 pool_size
        self._created = 0
        self._lock = threading.Lock()
        # 有连接归还时唤醒等待者，避免忙等
        self._returned = threading.Condition(self._lock)

    # ---------- 连接建立 ----------

    def _connect(self) -> clickhouse_connect.Client:
        return clickhouse_connect.get_client(
            host=os.getenv("CLICKHOUSE_HOST", "clickhouse"),
            port=int(os.getenv("CLICKHOUSE_PORT", "8123")),
            username=os.getenv("CLICKHOUSE_USER", "regime"),
            password=os.getenv("CLICKHOUSE_PASSWORD", ""),
            database=self._db,
            connect_timeout=5,
            send_receive_timeout=30,
        )

    def _connect_with_retry(self) -> clickhouse_connect.Client:
        """建立并**实际验证**一条连接，失败按退避重试。"""
        last: Exception | None = None
        for attempt in range(1, self._max + 1):
            try:
                c = self._connect()
                c.query("SELECT 1")          # 真正验证可用，而非只看 socket
                log.info("ClickHouse 已连接（%s/%s）", os.getenv("CLICKHOUSE_HOST"), self._db)
                return c
            except Exception as e:  # noqa: BLE001
                last = e
                wait = self._backoff * attempt
                log.warning("ClickHouse 第 %d/%d 次连接失败（%s），%.0fs 后重试",
                            attempt, self._max, e, wait)
                time.sleep(wait)
        raise ClickHouseUnavailable(
            f"ClickHouse 在 {self._max} 次重试后仍不可用: {last}")

    # ---------- 池的借还 ----------

    @contextlib.contextmanager
    def _borrow(self):
        """独占借出一个 client。成功则归还；失败则丢弃，避免坏连接回到空闲池。"""
        client = self._acquire()
        try:
            yield client
        except Exception:
            self._discard(client)
            raise
        else:
            self._release(client)

    def _acquire(self) -> clickhouse_connect.Client:
        while True:
            with self._returned:
                # 1) 有空闲的直接拿
                if self._idle:
                    return self._idle.pop()
                # 2) 还没到池上限，新建一条
                if self._created < self._pool_size:
                    self._created += 1     # 先占位，避免并发下超建
                    break
                # 3) 已达上限，等别人归还
                self._returned.wait(timeout=5)

        # 在锁外建连接：建连接要花几百毫秒，持锁会拖垮所有查询
        try:
            return self._connect_with_retry()
        except Exception:
            with self._returned:           # 建连失败要把名额还回去
                self._created -= 1
                self._returned.notify()
            raise

    def _release(self, client: clickhouse_connect.Client) -> None:
        with self._returned:
            self._idle.append(client)
            self._returned.notify()

    def _discard(self, client: clickhouse_connect.Client) -> None:
        """丢弃一条坏连接，并把名额还回池。

        坏连接留在池里会持续污染后续查询（协议错位、连接被服务端关闭），
        必须丢弃而不是归还。
        """
        with self._returned:
            self._created -= 1
            self._returned.notify()
        with contextlib.suppress(Exception):
            client.close()

    # ---------- 对外 API ----------

    def query(self, *args: Any, **kwargs: Any):
        """执行查询。连接失效时由 _borrow 丢弃，下次再借会新建。"""
        with self._borrow() as c:
            return c.query(*args, **kwargs)

    def command(self, *args: Any, **kwargs: Any):
        with self._borrow() as c:
            return c.command(*args, **kwargs)


def build_client(database: str, pool_size: int | None = None) -> ResilientClickHouseClient:
    """构造客户端。pool_size 缺省读环境变量 CLICKHOUSE_POOL_SIZE，再缺省 4。"""
    if pool_size is None:
        pool_size = int(os.getenv("CLICKHOUSE_POOL_SIZE", "4"))
    return ResilientClickHouseClient(database, pool_size=pool_size)