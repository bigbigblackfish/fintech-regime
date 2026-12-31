"""宏观 MCP 采集目标（configs/macro_targets.json）。"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

_DEFAULT_REL = Path("configs/macro_targets.json")
_FREQ = frozenset({"D", "W", "M", "Q"})


def repo_root() -> Path:
    env = os.environ.get("REGIME_REPO_ROOT")
    if env:
        return Path(env).resolve()
    return Path(__file__).resolve().parents[2]


def targets_path() -> Path:
    override = os.environ.get("MACRO_TARGETS_CONFIG")
    if override:
        return Path(override).resolve()
    return repo_root() / _DEFAULT_REL


def load_macro_config() -> dict[str, Any]:
    path = targets_path()
    if not path.is_file():
        raise FileNotFoundError(f"宏观采集目标未配置: {path}")
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def load_indicators() -> list[dict[str, Any]]:
    cfg = load_macro_config()
    out: list[dict[str, Any]] = []
    for raw in cfg.get("indicators") or []:
        code = str(raw.get("code") or "").strip()
        name = str(raw.get("name") or "").strip()
        freq = str(raw.get("frequency") or "M").strip().upper()[:1]
        if not code or not name or freq not in _FREQ:
            raise ValueError(f"非法宏观指标项: {raw!r}")
        out.append({
            "code": code,
            "name": name,
            "frequency": freq,
            "unit": str(raw.get("unit") or "").strip(),
            "stat_source": str(raw.get("stat_source") or "").strip(),
            "wind_code": str(raw.get("wind_code") or "").strip(),
            "mx_query": str(raw.get("mx_query") or name).strip(),
        })
    return out


def load_chain() -> list[dict[str, str]]:
    cfg = load_macro_config()
    chain = cfg.get("mcp_chain") or []
    return [
        {
            "source": str(s.get("source") or ""),
            "server": str(s.get("server") or ""),
            "tool": str(s.get("tool") or ""),
        }
        for s in chain
        if s.get("server") and s.get("tool")
    ]


def default_lookback_days() -> int:
    cfg = load_macro_config()
    return int(cfg.get("default_lookback_days") or 45)
