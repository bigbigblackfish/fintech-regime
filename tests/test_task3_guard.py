"""登录令牌与限流。不连接真实 Redis，也不依赖 Web 框架。"""
import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages"))

from core.guard import (  # noqa: E402
    GuardMiddleware,
    check_password,
    clear_memory_limits,
    issue_token,
    over_limit,
    read_token,
)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "unit-test-secret")
    monkeypatch.setenv("ANALYST_PASSWORD", "analyst-secret")
    monkeypatch.setenv("INTERN_PASSWORD", "intern-secret")
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")
    monkeypatch.setenv("RATE_LIMIT_MAX", "2")
    monkeypatch.setenv("RATE_LIMIT_WINDOW", "60")
    clear_memory_limits()
    yield
    clear_memory_limits()


async def _inner(scope, receive, send):
    body = b"{}"
    await send({
        "type": "http.response.start",
        "status": 200,
        "headers": [(b"content-type", b"application/json")],
    })
    await send({"type": "http.response.body", "body": body})


def _call(method: str, path: str, headers: dict | None = None) -> int:
    app = GuardMiddleware(_inner)
    messages = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        messages.append(message)

    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": method,
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": [
            (k.lower().encode(), v.encode())
            for k, v in (headers or {}).items()
        ],
        "client": ("127.0.0.1", 1234),
        "server": ("test", 80),
        "scheme": "http",
    }
    asyncio.run(app(scope, receive, send))
    start = next(item for item in messages if item["type"] == "http.response.start")
    return start["status"]


def test_token_roundtrip():
    token = issue_token("analyst", "analyst")
    claims = read_token(token)
    assert claims["sub"] == "analyst"
    assert claims["role"] == "analyst"
    assert read_token(token + "x") is None


def test_password_and_health_stay_open():
    assert check_password("analyst", "analyst-secret") == "analyst"
    assert check_password("intern", "wrong") is None
    assert _call("GET", "/health") == 200
    assert _call("POST", "/api/v1/auth/login") == 200
    assert _call("GET", "/api/v1/bars") == 401


def test_business_route_accepts_bearer_and_limits():
    token = issue_token("analyst", "analyst")
    headers = {"Authorization": f"Bearer {token}"}
    assert _call("GET", "/api/v1/bars", headers) == 200
    assert _call("GET", "/api/v1/bars", headers) == 200
    assert _call("GET", "/api/v1/bars", headers) == 429
    assert over_limit("analyst", "/api/v1/bars") is True


def test_secret_required(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "")
    with pytest.raises(RuntimeError):
        issue_token("analyst", "analyst")
