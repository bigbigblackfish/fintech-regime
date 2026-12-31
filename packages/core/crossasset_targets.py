"""跨资产 MCP 固定采集目标（configs/crossasset_targets.json）。"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

_DEFAULT_REL = Path("configs/crossasset_targets.json")
_ASSET_CLASSES = frozenset({"FX", "BOND", "COMMODITY"})
_CODE_RE = re.compile(r"^\d{6,12}$")


def repo_root() -> Path:
    env = os.environ.get("REGIME_REPO_ROOT")
    if env:
        return Path(env).resolve()
    return Path(__file__).resolve().parents[2]


def targets_path() -> Path:
    override = os.environ.get("CROSSASSET_TARGETS_CONFIG")
    if override:
        return Path(override).resolve()
    return repo_root() / _DEFAULT_REL


def load_crossasset_config() -> dict[str, Any]:
    path = targets_path()
    if not path.is_file():
        raise FileNotFoundError(f"跨资产采集目标未配置: {path}")
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def load_indicators() -> list[dict[str, Any]]:
    cfg = load_crossasset_config()
    return list(cfg.get("indicators") or [])


def load_excluded() -> list[dict[str, Any]]:
    cfg = load_crossasset_config()
    return list(cfg.get("excluded") or [])


def mcp_tool_id() -> str:
    cfg = load_crossasset_config()
    return str(cfg.get("mcp_tool_id") or "mcp__http-service-JY__MacroIndustryData")


def default_history_start() -> str:
    cfg = load_crossasset_config()
    return str(cfg.get("default_history_start") or "2023-10-09")


def validate_indicator(raw: dict[str, Any]) -> dict[str, Any]:
    asset = str(raw.get("asset_class") or "").strip().upper()
    if asset not in _ASSET_CLASSES:
        raise ValueError(f"asset_class 必须是 FX、BOND、COMMODITY 之一，收到 {asset!r}")
    code = str(raw.get("code") or "").strip()
    if not _CODE_RE.match(code):
        raise ValueError(f"指标 code 须为 6～12 位数字，收到 {code!r}")
    name = str(raw.get("name") or "").strip()
    if not name:
        raise ValueError("name 不能为空")
    unit = str(raw.get("unit") or "").strip()
    if not unit:
        raise ValueError("unit 不能为空")
    try:
        lo = float(raw["lo"])
        hi = float(raw["hi"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("lo、hi 必须为数值") from exc
    if lo >= hi:
        raise ValueError("lo 必须小于 hi")
    reason = str(raw.get("selection_reason") or "").strip()
    if len(reason) < 4:
        raise ValueError("selection_reason 必填，说明为何纳入代表清单（便于答辩与审计）")
    out: dict[str, Any] = {
        "asset_class": asset,
        "code": code,
        "name": name,
        "unit": unit,
        "lo": lo,
        "hi": hi,
        "selection_reason": reason,
    }
    if raw.get("dedup"):
        out["dedup"] = True
    return out


def normalize_config(cfg: dict[str, Any]) -> dict[str, Any]:
    indicators = [validate_indicator(x) for x in (cfg.get("indicators") or [])]
    codes = [i["code"] for i in indicators]
    if len(codes) != len(set(codes)):
        raise ValueError("indicators 中存在重复的 code")
    excluded = []
    for row in cfg.get("excluded") or []:
        if not isinstance(row, dict):
            continue
        excluded.append({
            "code": str(row.get("code") or "").strip(),
            "name": str(row.get("name") or "").strip(),
            "reason": str(row.get("reason") or "").strip(),
        })
    active = {c for c in codes}
    for row in excluded:
        if row["code"] and row["code"] in active:
            raise ValueError(f"指标 {row['code']} 同时在 indicators 与 excluded 中")
    try:
        base = load_crossasset_config()
    except FileNotFoundError:
        base = {}
    return {
        "version": str(cfg.get("version") or base.get("version") or "1"),
        "scenario_code": str(cfg.get("scenario_code") or base.get("scenario_code") or "crossasset_macro_daily"),
        "mcp_tool_id": str(cfg.get("mcp_tool_id") or base.get("mcp_tool_id") or mcp_tool_id()),
        "default_history_start": str(
            cfg.get("default_history_start") or base.get("default_history_start") or "2023-10-09"
        ),
        "selection_policy": cfg.get("selection_policy") or base.get("selection_policy") or {},
        "indicators": indicators,
        "excluded": excluded,
    }


def save_crossasset_config(cfg: dict[str, Any]) -> Path:
    normalized = normalize_config(cfg)
    path = targets_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(normalized, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
    return path


def merge_crossasset_rows(existing: list[dict], fresh: list[dict]) -> list[dict]:
    """按 (indicator_code, trade_date) 合并增量采集行。"""
    idx: dict[tuple[str, str], dict] = {}
    for r in existing:
        idx[(str(r["indicator_code"]), str(r["trade_date"]))] = r
    for r in fresh:
        idx[(str(r["indicator_code"]), str(r["trade_date"]))] = r
    return sorted(idx.values(), key=lambda r: (r["indicator_code"], r["trade_date"]))
