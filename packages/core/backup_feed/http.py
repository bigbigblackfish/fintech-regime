"""统一 HTTP 客户端。

集中处理公开数据源的四个共性坑（docs/16 §1）：
1. Python SSL 校验失败 → 统一用 certifi 证书包建 context；
2. GBK / UTF-8 混用 → 每个调用点显式声明编码，禁止猜；
3. 东财限流（HTTP 567 / 000） → 由 ratelimit.CircuitBreaker 处理，这里只抛 HttpError；
4. pdf.dfcfw.com 机器人挑战 → fetch_binary 走 curl 子进程并校验 %PDF 首字节。

只依赖标准库 + 可选 certifi，便于在 .venv-test（无 requests）里跑单测。
transport 可注入，单测不需要真实网络。
"""
from __future__ import annotations

import json
import ssl
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable, Mapping, Optional

try:  # 本机 Python 自带 CA 会校验失败（docs/15 §1.2），优先用 certifi
    import certifi

    def _ssl_context() -> ssl.SSLContext:
        return ssl.create_default_context(cafile=certifi.where())
except ImportError:  # pragma: no cover - 容器内未装 certifi 时的兜底
    def _ssl_context() -> ssl.SSLContext:
        return ssl.create_default_context()


class HttpError(Exception):
    """带状态码的网络错误。status=0 表示连接被断（RemoteDisconnected 等）。"""

    def __init__(self, url: str, status: int, detail: str = ""):
        self.url = url
        self.status = status
        self.detail = detail
        super().__init__(f"HTTP {status} {url} {detail[:160]}")


class BotChallenge(Exception):
    """二进制下载命中机器人挑战：HTTP 200 但内容不是声明的文件类型。"""


Transport = Callable[[str, Optional[Mapping[str, str]], float, ssl.SSLContext], bytes]


def _urllib_transport(url: str, headers: Optional[Mapping[str, str]],
                      timeout: float, ctx: ssl.SSLContext) -> bytes:
    req = urllib.request.Request(url, headers=dict(headers or {}))
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        return resp.read()


class HttpClient:
    """单源最大并发 4；每主机最小请求间隔，避免触发东财全局限流。"""

    def __init__(self, *, timeout: float = 20.0, min_interval: float = 0.5,
                 max_concurrency: int = 4, transport: Optional[Transport] = None):
        self.timeout = timeout
        self.min_interval = min_interval
        self._ctx = _ssl_context()
        self._sem = threading.Semaphore(max_concurrency)
        self._lock = threading.Lock()
        self._last: dict[str, float] = {}
        self._transport = transport or _urllib_transport

    # ---------------------------------------------------------------- base
    def _throttle(self, url: str) -> None:
        host = urllib.parse.urlsplit(url).netloc
        with self._lock:
            wait = self._last.get(host, 0.0) + self.min_interval - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._last[host] = time.monotonic()

    def get_bytes(self, url: str, *, headers: Optional[Mapping[str, str]] = None) -> bytes:
        """异常统一在这里包成 HttpError：HTTPError 带真实状态码，
        其余网络故障（RemoteDisconnected / 超时）归 status=0，交给熔断器切源。"""
        with self._sem:
            self._throttle(url)
            try:
                return self._transport(url, headers, self.timeout, self._ctx)
            except HttpError:
                raise
            except urllib.error.HTTPError as exc:
                try:
                    body = exc.read()[:200]
                except Exception:  # HTTPError 允许 fp 为 None
                    body = b""
                raise HttpError(url, exc.code,
                                body.decode("utf-8", "ignore")) from None
            except Exception as exc:
                raise HttpError(url, 0, repr(exc)) from None

    # ---------------------------------------------------------------- text
    def get_text(self, url: str, *, encoding: str = "utf-8",
                 headers: Optional[Mapping[str, str]] = None) -> str:
        body = self.get_bytes(url, headers=headers)
        return body.decode(encoding, errors="ignore")

    def get_json(self, url: str, *, headers: Optional[Mapping[str, str]] = None):
        return json.loads(self.get_text(url, encoding="utf-8", headers=headers))

    # ------------------------------------------------------------- binary
    def fetch_binary(self, url: str, *, magic: bytes = b"%PDF",
                     curl_timeout: int = 60) -> bytes:
        """PDF 等二进制。必须走 curl：Python 会被 TencentEdgeOne 下发 JS 挑战，
        且响应仍是 HTTP 200 + application/pdf，不校验首字节会静默存成 .js
        （docs/16 §1.5 实测）。"""
        out = subprocess.run(
            ["curl", "-s", "-m", str(curl_timeout), url],
            capture_output=True,
        ).stdout
        if not out.startswith(magic):
            raise BotChallenge(f"{url} 首字节 {out[:32]!r} 不是 {magic!r}，疑似 Bot 挑战")
        return out