"""应用内 MCP 服务注册表配置（不依赖 IDE / Agent 平台）。"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

_ENV_REF = re.compile(r"^\$\{([A-Za-z_][A-Za-z0-9_]*)\}$")
_ENV_INLINE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def _substitute_inline(s: str) -> str:
    def repl(m: re.Match[str]) -> str:
        key = m.group(1)
        val = os.environ.get(key, "").strip()
        if not val:
            raise RuntimeError(
                f"MCP 配置引用 ${{{key}}} 但环境变量未设置（请在 .env 中配置）"
            )
        return val

    return _ENV_INLINE.sub(repl, s)


# 仓库根：packages/core → 上两级
_REPO_ROOT = Path(__file__).resolve().parents[2]


def repo_root() -> Path:
    return Path(os.environ.get("REGIME_REPO_ROOT", str(_REPO_ROOT))).resolve()


def default_config_paths() -> list[Path]:
    root = repo_root()
    custom = os.environ.get("MCP_SERVERS_CONFIG", "").strip()
    paths: list[Path] = []
    if custom:
        paths.append(Path(custom).expanduser())
    paths.extend([
        root / "configs" / "mcp_servers.json",
        root / "mcp.json",  # 兼容旧路径，仍 gitignore
    ])
    return paths


def _expand_value(val: Any) -> Any:
    if isinstance(val, str):
        s = val.strip()
        if _ENV_INLINE.search(s):
            return _substitute_inline(s)
        m = _ENV_REF.match(s)
        if m:
            key = m.group(1)
            if key not in os.environ or not os.environ[key].strip():
                raise RuntimeError(
                    f"MCP 配置引用 ${{{key}}} 但环境变量未设置（请在 .env 中配置）"
                )
            return os.environ[key].strip()
        return val
    if isinstance(val, dict):
        return {k: _expand_value(v) for k, v in val.items()}
    if isinstance(val, list):
        return [_expand_value(x) for x in val]
    return val


def ensure_repo_env() -> None:
    """把仓库根 .env 补进进程环境。已存在的变量不覆盖，避免冲掉容器注入值。"""
    path = repo_root() / ".env"
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        key, val = s.split("=", 1)
        key = key.strip()
        if not key or key in os.environ:
            continue
        os.environ[key] = val.strip().strip('"').strip("'")


def load_mcp_servers_merged() -> dict[str, dict[str, Any]]:
    """正式配置优先。mcp.json 里多出来的源（如 Wind）补进来，供取数降级。"""
    try:
        primary = load_mcp_servers()
    except (FileNotFoundError, RuntimeError, ValueError, OSError):
        primary = {}
    extra = repo_root() / "mcp.json"
    if not extra.is_file():
        return primary
    raw = json.loads(extra.read_text(encoding="utf-8"))
    servers = raw.get("mcpServers") or {}
    if not isinstance(servers, dict):
        return primary
    merged = dict(primary)
    for key, cfg in servers.items():
        if key in merged or not isinstance(cfg, dict):
            continue
        merged[key] = _expand_value(cfg)
    return merged


def load_mcp_servers() -> dict[str, dict[str, Any]]:
    """读取 mcpServers 段；首个存在的配置文件为准。"""
    ensure_repo_env()
    last_err: Exception | None = None
    for path in default_config_paths():
        if not path.is_file():
            continue
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            servers = raw.get("mcpServers") or raw
            if not isinstance(servers, dict):
                raise ValueError("配置格式错误：需要 mcpServers 对象")
            expanded = _expand_value(servers)
            return expanded
        except Exception as e:
            last_err = e
            raise RuntimeError(f"加载 MCP 配置失败 {path}: {e}") from e
    msg = "未找到 MCP 配置文件。请复制 configs/mcp_servers.json.example → configs/mcp_servers.json"
    if last_err:
        msg += f"（上次错误: {last_err}）"
    raise FileNotFoundError(msg)


def _read_mcp_servers_raw() -> tuple[dict[str, Any], str]:
    """读注册表原文，不展开环境变量。正式文件优先，没有则用示例。"""
    for path in default_config_paths():
        if path.is_file():
            raw = json.loads(path.read_text(encoding="utf-8"))
            servers = raw.get("mcpServers") or raw
            if not isinstance(servers, dict):
                raise ValueError(f"配置格式错误：{path} 需要 mcpServers 对象")
            return servers, "config"
    example = repo_root() / "configs" / "mcp_servers.json.example"
    if example.is_file():
        raw = json.loads(example.read_text(encoding="utf-8"))
        servers = raw.get("mcpServers") or raw
        if not isinstance(servers, dict):
            raise ValueError("configs/mcp_servers.json.example 需要 mcpServers 对象")
        return servers, "example"
    raise FileNotFoundError(
        "未找到 MCP 配置文件。请复制 configs/mcp_servers.json.example → configs/mcp_servers.json"
    )


def list_registered_servers() -> list[dict[str, Any]]:
    """供 API 展示。不展开凭据，Authorization 固定写成 <redacted>。"""
    ensure_repo_env()
    servers, source = _read_mcp_servers_raw()
    token_set = bool(os.environ.get("MCP_GATEWAY_TOKEN", "").strip())
    out: list[dict[str, Any]] = []
    for name, cfg in servers.items():
        if not isinstance(cfg, dict):
            continue
        headers = dict(cfg.get("headers") or {})
        if "Authorization" in headers:
            headers["Authorization"] = "<redacted>"
        out.append({
            "server_key": name,
            "type": cfg.get("type", "streamable-http"),
            "url": cfg.get("url"),
            "enabled": cfg.get("enabled", True),
            "description": cfg.get("description"),
            "timeout_ms": cfg.get("timeout"),
            "headers": headers,
            "credential_configured": token_set,
            "config_source": source,
        })
    return out
