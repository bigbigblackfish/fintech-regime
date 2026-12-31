"""MCP 工具目录查询 —— 读 MySQL mcp_tool_catalog / mcp_tool_playbook。"""
from __future__ import annotations

import re
from typing import Any

_TOOL_ID_RE = re.compile(r"^mcp__([a-zA-Z0-9-]+)__([a-zA-Z0-9_]+)$")

# 目录表 mcp_server 枚举 → mcp.json 里的 server 键
MCP_SERVER_TO_JSON: dict[str, str] = {
    "jy": "http-service-JY",
    "tinysoft": "http-service-tinysoft",
    "gangtise": "http-service-gangtise",
}


def parse_tool_id(tool_id: str) -> tuple[str, str]:
    """mcp__http-service-JY__MacroIndustryData → (http-service-JY, MacroIndustryData)。"""
    m = _TOOL_ID_RE.match(tool_id.strip())
    if not m:
        raise ValueError(f"非法 tool_id: {tool_id}")
    return m.group(1), m.group(2)


def list_tools(
    conn,
    *,
    tool_group: str | None = None,
    asset_class: str | None = None,
    mcp_server: str | None = None,
    used_only: bool = False,
    limit: int = 100,
) -> list[dict[str, Any]]:
    import pymysql.cursors

    limit = min(max(int(limit), 1), 500)
    sql = (
        "SELECT tool_id, mcp_server, short_name, tool_group, asset_class, granularity, "
        "purpose, pit_available, csv_export, batch_capable, used_in_project, project_use, caveat "
        "FROM mcp_tool_catalog WHERE 1=1"
    )
    params: list[Any] = []
    if tool_group:
        sql += " AND tool_group = %s"
        params.append(tool_group)
    if asset_class:
        sql += " AND asset_class = %s"
        params.append(asset_class)
    if mcp_server:
        sql += " AND mcp_server = %s"
        params.append(mcp_server)
    if used_only:
        sql += " AND used_in_project = 1"
    sql += " ORDER BY tool_group, asset_class, short_name LIMIT %s"
    params.append(limit)
    with conn.cursor(pymysql.cursors.DictCursor) as cur:
        cur.execute(sql, params)
        return list(cur.fetchall())


def get_tool(conn, tool_id: str) -> dict[str, Any] | None:
    import pymysql.cursors

    with conn.cursor(pymysql.cursors.DictCursor) as cur:
        cur.execute("SELECT * FROM mcp_tool_catalog WHERE tool_id = %s", (tool_id,))
        return cur.fetchone()


def get_tool_by_short_name(conn, short_name: str, mcp_server: str = "jy") -> dict[str, Any] | None:
    import pymysql.cursors

    with conn.cursor(pymysql.cursors.DictCursor) as cur:
        cur.execute(
            "SELECT * FROM mcp_tool_catalog WHERE short_name = %s AND mcp_server = %s LIMIT 1",
            (short_name, mcp_server),
        )
        return cur.fetchone()


def list_playbook(conn, scenario_code: str | None = None) -> list[dict[str, Any]]:
    import pymysql.cursors

    with conn.cursor(pymysql.cursors.DictCursor) as cur:
        if scenario_code:
            cur.execute("SELECT * FROM mcp_tool_playbook WHERE scenario_code = %s", (scenario_code,))
            row = cur.fetchone()
            return [row] if row else []
        cur.execute("SELECT * FROM mcp_tool_playbook ORDER BY scenario_code")
        return list(cur.fetchall())


def resolve_playbook_tool(conn, scenario_code: str) -> str:
    rows = list_playbook(conn, scenario_code)
    if not rows:
        raise LookupError(f"无场景 playbook: {scenario_code}")
    return str(rows[0]["primary_tool"])
