"""mcp_catalog 解析与目录约束（不连库）。"""
import pytest

from mcp_catalog import MCP_SERVER_TO_JSON, parse_tool_id


def test_parse_tool_id_jy():
    srv, name = parse_tool_id("mcp__http-service-JY__MacroIndustryData")
    assert srv == "http-service-JY"
    assert name == "MacroIndustryData"


def test_parse_tool_id_gangtise():
    srv, name = parse_tool_id("mcp__http-service-gangtise__quote")
    assert srv == "http-service-gangtise"
    assert name == "quote"


def test_parse_tool_id_invalid():
    with pytest.raises(ValueError):
        parse_tool_id("MacroIndustryData")


def test_server_map_covers_catalog_enum():
    assert MCP_SERVER_TO_JSON["jy"] == "http-service-JY"
