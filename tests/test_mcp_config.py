import json
import os
from pathlib import Path

import pytest

from mcp_config import _expand_value, default_config_paths, repo_root


def test_expand_env():
    os.environ["TEST_MCP_TOKEN"] = "secret-value"
    try:
        assert _expand_value("${TEST_MCP_TOKEN}") == "secret-value"
    finally:
        del os.environ["TEST_MCP_TOKEN"]


def test_expand_env_missing():
    with pytest.raises(RuntimeError, match="未设置"):
        _expand_value("${__NO_SUCH_MCP_VAR__}")


def test_expand_inline_bearer():
    os.environ["TEST_MCP_TOKEN"] = "abc123"
    try:
        assert _expand_value("Bearer ${TEST_MCP_TOKEN}") == "Bearer abc123"
    finally:
        del os.environ["TEST_MCP_TOKEN"]


def test_default_config_paths_includes_configs():
    paths = default_config_paths()
    assert any("mcp_servers.json" in str(p) for p in paths)
    assert repo_root().is_dir()
