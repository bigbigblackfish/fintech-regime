"""JWT 校验与按用户限流。健康检查和登录不鉴权、不计入业务限额。

密钥只从环境变量 JWT_SECRET 读取。演示账号口令只从环境变量读取。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import threading
import time
from urllib.parse import parse_qs

_OPEN = {"/health", "/ready", "/docs", "/redoc", "/openapi.json", "/favicon.ico"}
_MEM: dict[str, int] = {}
_MEM_LOCK = threading.Lock()
_REDIS = None
_REDIS_BROKEN_UNTIL = 0.0


def _secret() -> str:
    secret = os.getenv("JWT_SECRET", "").strip()
    if not secret:
        raise RuntimeError("JWT_SECRET 未配置")
    return secret


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64decode(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def issue_token(
    sub: str,
    role: str,
    ttl_seconds: int = 8 * 3600,
    roles: list[str] | None = None,
) -> str:
    now = int(time.time())
    if roles is None:
        role_list = [role] if role else []
    else:
        role_list = [str(item) for item in roles if item]
    primary = role_list[0] if role_list else (role or "signed-in")
    header = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64(json.dumps(
        {"sub": sub, "role": primary, "roles": role_list, "iat": now, "exp": now + ttl_seconds},
        separators=(",", ":"),
    ).encode())
    signing = f"{header}.{payload}".encode()
    sig = _b64(hmac.new(_secret().encode(), signing, hashlib.sha256).digest())
    return f"{header}.{payload}.{sig}"


def read_token(token: str) -> dict | None:
    try:
        header_b, payload_b, sig_b = token.split(".")
        signing = f"{header_b}.{payload_b}".encode()
        expected = hmac.new(_secret().encode(), signing, hashlib.sha256).digest()
        if not hmac.compare_digest(_b64decode(sig_b), expected):
            return None
        payload = json.loads(_b64decode(payload_b))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        if not payload.get("sub") or not payload.get("role"):
            return None
        if isinstance(payload.get("roles"), list):
            payload["roles"] = [str(item) for item in payload["roles"] if item]
        else:
            payload["roles"] = [str(payload["role"])]
        payload["role"] = payload["roles"][0] if payload["roles"] else str(payload["role"])
        return payload
    except Exception:  # noqa: BLE001
        return None


def demo_users() -> dict[str, str]:
    return {
        "analyst": os.getenv("ANALYST_PASSWORD", ""),
        "intern": os.getenv("INTERN_PASSWORD", ""),
    }


def check_password(username: str, password: str) -> str | None:
    users = demo_users()
    expected = users.get(username) or ""
    if not expected or username not in users:
        return None
    if not hmac.compare_digest(password, expected):
        return None
    return username


def passwords_configured() -> bool:
    users = demo_users()
    return bool(users["analyst"] and users["intern"])


def clear_memory_limits() -> None:
    with _MEM_LOCK:
        _MEM.clear()


def _redis_client():
    global _REDIS, _REDIS_BROKEN_UNTIL
    now = time.monotonic()
    if now < _REDIS_BROKEN_UNTIL:
        return None
    if _REDIS is not None:
        return _REDIS
    try:
        import redis
        client = redis.Redis.from_url(
            os.getenv("REDIS_URL", "redis://redis:6379/0"),
            socket_connect_timeout=0.3,
            socket_timeout=0.3,
            decode_responses=True,
        )
        client.ping()
        _REDIS = client
        return client
    except Exception:  # noqa: BLE001
        _REDIS = None
        _REDIS_BROKEN_UNTIL = now + 5
        return None


def over_limit(sub: str, path: str) -> bool:
    """超过限额返回 True。Redis 不可用时改用进程内计数，限额仍然生效。"""
    limit = int(os.getenv("RATE_LIMIT_MAX", "100"))
    window = int(os.getenv("RATE_LIMIT_WINDOW", "60"))
    bucket = int(time.time() // max(window, 1))
    key = f"rl:{sub}:{path}:{bucket}"
    client = _redis_client()
    if client is not None:
        try:
            count = int(client.incr(key))
            if count == 1:
                client.expire(key, window + 1)
            return count > limit
        except Exception:  # noqa: BLE001
            global _REDIS, _REDIS_BROKEN_UNTIL
            _REDIS = None
            _REDIS_BROKEN_UNTIL = time.monotonic() + 5
    with _MEM_LOCK:
        count = _MEM.get(key, 0) + 1
        _MEM[key] = count
        if len(_MEM) > 4000:
            stale = [k for k in _MEM if not k.endswith(f":{bucket}")]
            for item in stale:
                _MEM.pop(item, None)
    return count > limit


def _is_open(method: str, path: str) -> bool:
    if path in _OPEN or path.startswith("/docs"):
        return True
    if method == "POST" and path == "/api/v1/auth/login":
        return True
    if method == "GET" and (path == "/graphql" or path.startswith("/graphql/")):
        return True
    return False


def _token_from_scope(scope) -> str:
    headers = {
        k.decode("latin1").lower(): v.decode("latin1")
        for k, v in scope.get("headers") or []
    }
    auth = headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    query = parse_qs((scope.get("query_string") or b"").decode("latin1"))
    values = query.get("token") or []
    return values[0].strip() if values else ""


def _reject_http(send, status: int, detail: str):
    body = json.dumps({"detail": detail}, ensure_ascii=False).encode()

    async def _send():
        await send({
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json; charset=utf-8"),
                (b"content-length", str(len(body)).encode()),
            ],
        })
        await send({"type": "http.response.body", "body": body})

    return _send()


def _reject_ws(send):
    body = json.dumps({"detail": "缺少认证令牌"}, ensure_ascii=False).encode()

    async def _send():
        await send({
            "type": "websocket.http.response.start",
            "status": 401,
            "headers": [
                (b"content-type", b"application/json; charset=utf-8"),
                (b"content-length", str(len(body)).encode()),
            ],
        })
        await send({"type": "websocket.http.response.body", "body": body})

    return _send()


class GuardMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        method = scope.get("method", "GET")
        path = scope.get("path") or "/"
        if _is_open(method, path):
            await self.app(scope, receive, send)
            return
        claims = read_token(_token_from_scope(scope))
        if claims is None:
            if scope["type"] == "websocket":
                await _reject_ws(send)
            else:
                await _reject_http(send, 401, "缺少认证令牌")
            return
        if scope["type"] == "http" and over_limit(str(claims["sub"]), path):
            await _reject_http(send, 429, "请求超限")
            return
        scope["auth"] = {
            "sub": claims["sub"],
            "role": claims["role"],
            "roles": list(claims.get("roles") or []),
        }
        await self.app(scope, receive, send)


def install_guard(app) -> None:
    app.add_middleware(GuardMiddleware)
