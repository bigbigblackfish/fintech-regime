"""已废弃：请使用 core.mcp_registry。保留模块名仅为兼容旧 MCP_BRIDGE_MODULE。"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[3]
if str(_ROOT / "packages") not in sys.path:
    sys.path.insert(0, str(_ROOT / "packages"))

from core.mcp_registry import call_tool, call_tool_by_scenario  # noqa: F401

__all__ = ["call_tool", "call_tool_by_scenario"]
