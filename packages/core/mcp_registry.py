"""
MCP 注册与调用 —— 应用内唯一入口。

注册来源：
  1. configs/mcp_servers.json（服务 URL / 鉴权，凭据走 .env 变量展开）
  2. MySQL mcp_tool_catalog（tool_id、分类、PIT 属性）
  3. MySQL mcp_tool_playbook（场景 → primary_tool）

调度来源（与 MCP 解耦，同属任务一）：
  ingestion_schedule + ingestion_job + ingestion_runner / ingestion-worker

不依赖 Cursor、Trae 或其它 Agent 平台的 MCP 编排。
"""
from __future__ import annotations

import os
import warnings
from typing import Any

from .mcp_catalog import get_tool, parse_tool_id, resolve_playbook_tool
from .mcp_config import list_registered_servers, load_mcp_servers
from .mcp_http_client import call_tool_http


def list_servers() -> list[dict[str, Any]]:
    return list_registered_servers()


def registered_server_keys() -> list[str]:
    return list(load_mcp_servers().keys())


def _validate_tool_in_catalog(tool_id: str) -> None:
    url = os.environ.get("MYSQL_URL", "").strip()
    if not url:
        return
    try:
        from .ingestion import connect_mysql

        conn = connect_mysql(url)
        try:
            if get_tool(conn, tool_id) is None:
                warnings.warn(
                    f"tool_id 未在 mcp_tool_catalog 登记: {tool_id}",
                    stacklevel=3,
                )
        finally:
            conn.close()
    except Exception:
        pass


def call_tool(tool_id: str, arguments: dict[str, Any]) -> Any:
    """
    按目录 tool_id 调用 MCP。
    例：mcp__http-service-JY__MacroIndustryData
    """
    tool_id = tool_id.strip()
    _validate_tool_in_catalog(tool_id)
    server_key, tool_name = parse_tool_id(tool_id)
    if server_key not in registered_server_keys():
        raise KeyError(
            f"tool_id 指向的服务 {server_key} 未在 configs/mcp_servers.json 注册"
        )
    return call_tool_http(server_key, tool_name, arguments)


def call_tool_by_scenario(scenario_code: str, arguments: dict[str, Any]) -> Any:
    """按 mcp_tool_playbook 场景的 primary_tool 调用。"""
    url = os.environ.get("MYSQL_URL", "").strip()
    if not url:
        raise RuntimeError("call_tool_by_scenario 需要 MYSQL_URL（读取 playbook）")
    from .ingestion import connect_mysql

    conn = connect_mysql(url)
    try:
        tid = resolve_playbook_tool(conn, scenario_code)
    finally:
        conn.close()
    return call_tool(tid, arguments)
