"""跨资产固定目标配置。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages"))

from core.crossasset_targets import (
    load_crossasset_config,
    load_indicators,
    merge_crossasset_rows,
    targets_path,
    validate_indicator,
)


def test_targets_file_exists():
    p = targets_path()
    assert p.is_file(), f"missing {p}"


def test_six_active_indicators():
    inds = load_indicators()
    assert len(inds) == 6
    codes = {i["code"] for i in inds}
    assert "110253785" in codes
    assert "110096210" not in codes


def test_config_tool_id():
    cfg = load_crossasset_config()
    assert "MacroIndustryData" in cfg["mcp_tool_id"]


def test_merge_overwrites_same_key():
    a = [{"indicator_code": "1", "trade_date": "2026-01-01", "value": "1"}]
    b = [{"indicator_code": "1", "trade_date": "2026-01-01", "value": "2"}]
    m = merge_crossasset_rows(a, b)
    assert len(m) == 1
    assert m[0]["value"] == "2"


def test_validate_requires_selection_reason():
    with pytest.raises(ValueError, match="selection_reason"):
        validate_indicator({
            "asset_class": "FX",
            "code": "110253785",
            "name": "test",
            "unit": "x",
            "lo": 1,
            "hi": 2,
            "selection_reason": "",
        })


def test_repo_root_env(monkeypatch, tmp_path):
    monkeypatch.setenv("REGIME_REPO_ROOT", str(tmp_path))
    cfg_path = tmp_path / "configs" / "crossasset_targets.json"
    cfg_path.parent.mkdir(parents=True)
    cfg_path.write_text('{"indicators":[],"excluded":[]}', encoding="utf-8")
    monkeypatch.setenv("CROSSASSET_TARGETS_CONFIG", str(cfg_path))
    assert load_indicators() == []
