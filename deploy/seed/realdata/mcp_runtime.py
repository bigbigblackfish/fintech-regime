"""任务一 MCP 调用入口：转发至应用 core.mcp_registry（不经过 Agent 平台）。"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[3]
if str(_ROOT / "packages") not in sys.path:
    sys.path.insert(0, str(_ROOT / "packages"))


def call_tool(full_name: str, arguments: dict[str, Any]) -> Any:
    from core.mcp_registry import call_tool as _call

    return _call(full_name, arguments)
