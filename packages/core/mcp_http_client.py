"""Streamable HTTP MCP 客户端（应用进程内直连网关）。"""
from __future__ import annotations

import json
from typing import Any

from .mcp_config import load_mcp_servers, load_mcp_servers_merged


def _content_to_python(result: Any) -> Any:
    if result is None:
        return None
    sc = getattr(result, "structured_content", None)
    if sc is not None:
        return sc
    if isinstance(result, dict):
        if "structuredContent" in result:
            return result["structuredContent"]
    blocks = getattr(result, "content", None) or []
    texts: list[str] = []
    for b in blocks:
        t = getattr(b, "text", None)
        if t is None and isinstance(b, dict):
            t = b.get("text")
        if t:
            texts.append(str(t))
    if not texts:
        return result
    joined = "\n".join(texts)
    try:
        return json.loads(joined)
    except json.JSONDecodeError:
        return joined


async def call_tool_async(server_key: str, tool_name: str, arguments: dict[str, Any]) -> Any:
    servers = load_mcp_servers()
    if server_key not in servers:
        raise KeyError(f"未注册的 MCP 服务: {server_key!r}，已注册: {list(servers.keys())}")
    cfg = servers[server_key]
    if not cfg.get("enabled", True):
        raise RuntimeError(f"MCP 服务已禁用: {server_key}")
    url = str(cfg.get("url", "")).rstrip("/")
    if not url:
        raise ValueError(f"{server_key} 缺少 url")
    headers = dict(cfg.get("headers") or {})
    timeout_ms = int(cfg.get("timeout") or 30000)
    read_timeout = max(timeout_ms / 1000.0, 120.0)

    try:
        import httpx
        from mcp import Client
        from mcp.client.streamable_http import streamable_http_client
    except ImportError as e:
        raise RuntimeError(
            "请安装应用 MCP 依赖：pip install -r deploy/seed/realdata/requirements-mcp.txt"
        ) from e

    async with httpx.AsyncClient(
        headers=headers,
        timeout=httpx.Timeout(30.0, read=read_timeout),
        follow_redirects=True,
    ) as http_client:
        transport = streamable_http_client(url, http_client=http_client)
        async with Client(transport) as client:
            result = await client.call_tool(tool_name, arguments)
            if getattr(result, "is_error", False):
                raise RuntimeError(f"MCP 工具 {tool_name} 返回错误: {_content_to_python(result)}")
            return _content_to_python(result)


def _flatten_error(exc: BaseException) -> str:
    parts = [str(exc)]
    for sub in getattr(exc, "exceptions", ()) or ():
        parts.append(_flatten_error(sub))
    return " ".join(parts)


def parse_rpc_response(response) -> dict:
    """网关有的回 JSON，Wind 回 text/event-stream。两种都要能读。"""
    ctype = (response.headers.get("content-type") or "").lower()
    text = response.text or ""
    if "text/event-stream" in ctype or text.lstrip().startswith("event:"):
        data = ""
        for line in text.splitlines():
            if line.startswith("data:"):
                data += line[5:].strip()
        if not data:
            raise RuntimeError(f"MCP 事件流没有 data，HTTP {response.status_code}")
        return json.loads(data)
    return response.json()


def _call_jsonrpc(
    server_key: str,
    tool_name: str,
    arguments: dict[str, Any],
    servers: dict[str, Any] | None = None,
) -> Any:
    """gangtise 网关不接受当前 SDK 的协议探测，握手返回 Not Found。

    同一地址用 JSON-RPC initialize + tools/call 可以取数，这里作为应用内回退。
    """
    import httpx

    servers = servers if servers is not None else load_mcp_servers()
    if server_key not in servers:
        raise KeyError(f"未注册的 MCP 服务: {server_key}")
    cfg = servers[server_key]
    # gangtise 的可用地址带末尾斜杠，去掉之后网关返回 404。
    url = str(cfg.get("url", ""))
    headers = dict(cfg.get("headers") or {})
    headers["Accept"] = "application/json, text/event-stream"
    headers["Content-Type"] = "application/json"
    init = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "regime", "version": "1"},
        },
    }
    call = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {"name": tool_name, "arguments": arguments},
    }
    timeout = httpx.Timeout(30.0, read=180.0)
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        client.post(url, json=init, headers=headers)
        response = client.post(url, json=call, headers=headers)
        response.raise_for_status()
        body = parse_rpc_response(response)
    if body.get("error"):
        raise RuntimeError(f"MCP 工具 {tool_name} 返回错误: {body['error']}")
    result = body.get("result") or {}
    if result.get("isError"):
        raise RuntimeError(f"MCP 工具 {tool_name} 返回错误: {result}")
    texts: list[str] = []
    for block in result.get("content") or []:
        if isinstance(block, dict) and block.get("text"):
            texts.append(str(block["text"]))
    joined = "\n".join(texts)
    if not joined:
        return result
    try:
        return json.loads(joined)
    except json.JSONDecodeError:
        return joined


def call_tool_http(
    server_key: str,
    tool_name: str,
    arguments: dict[str, Any],
    servers: dict[str, Any] | None = None,
) -> Any:
    import anyio

    # gangtise / Wind / MX 的握手和 SDK 探测不一致，直接走 JSON-RPC。
    # mx-ds-mcp 只登记在仓库 mcp.json（合并注册表），调用方没传时取合并表。
    if (
        server_key == "http-service-gangtise"
        or server_key.startswith("wind-")
        or server_key == "mx-ds-mcp"
    ):
        merged = servers if servers is not None else load_mcp_servers_merged()
        return _call_jsonrpc(server_key, tool_name, arguments, merged)
    try:
        return anyio.run(call_tool_async, server_key, tool_name, arguments)
    except BaseException as exc:
        text = _flatten_error(exc)
        if "Not Found" not in text and "validation error" not in text.lower():
            raise
        return _call_jsonrpc(server_key, tool_name, arguments, servers)


def probe_initialize(
    server_key: str,
    servers: dict[str, Any] | None = None,
    timeout_s: float = 10.0,
) -> dict[str, Any]:
    """单次 JSON-RPC initialize 握手探测（docs/35 MCP 健康检查）。

    只发握手请求，不发 tools/call，不消耗业务 token。
    返回原始事实，不做失败分类（分类见 core.mcp_health.classify_failure）：
      {ok, elapsed_ms, http_status, error_class, error_brief}
    """
    import time

    import httpx

    servers = servers if servers is not None else load_mcp_servers()
    if server_key not in servers:
        raise KeyError(f"未注册的 MCP 服务: {server_key}")
    cfg = servers[server_key]
    url = str(cfg.get("url", ""))
    headers = dict(cfg.get("headers") or {})
    headers["Accept"] = "application/json, text/event-stream"
    headers["Content-Type"] = "application/json"
    init = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "regime-health", "version": "1"},
        },
    }
    started = time.monotonic()

    def _result(ok: bool, http_status: int | None, error_class: str | None, error_brief: str | None) -> dict[str, Any]:
        return {
            "ok": ok,
            "elapsed_ms": int((time.monotonic() - started) * 1000),
            "http_status": http_status,
            "error_class": error_class,
            "error_brief": None if error_brief is None else str(error_brief)[:120],
        }

    try:
        with httpx.Client(
            timeout=httpx.Timeout(timeout_s, read=timeout_s), follow_redirects=True,
        ) as client:
            resp = client.post(url, json=init, headers=headers)
    except Exception as exc:  # noqa: BLE001 — 探测失败是预期内的观测事实
        return _result(False, None, type(exc).__name__, str(exc))

    if resp.status_code != 200:
        return _result(False, resp.status_code, "HTTPStatus", f"HTTP {resp.status_code}")
    try:
        body = parse_rpc_response(resp)
    except Exception as exc:  # noqa: BLE001
        return _result(False, resp.status_code, type(exc).__name__, str(exc))
    if isinstance(body, dict) and body.get("error"):
        return _result(False, resp.status_code, "RPCError", body.get("error"))
    return _result(True, resp.status_code, None, None)
