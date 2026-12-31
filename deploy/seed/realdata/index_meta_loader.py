"""指数主数据：宽基/风格内置 + 申万行业指数目录（index_catalog.json）。

处理入口（改代码后缀从这里开始）：
1. 本文件 ``BENCHMARK_INDEX_META`` —— 宽基/风格指数的权威代码与中文名；
2. ``raw/index_catalog.json`` —— 申万行业指数（多为 ``*.SWI``）；
3. 存量库迁移：``migrate_index_csi_suffix.py``（把错误 ``.SH`` 行迁到 ``.CSI``）。

后缀约定（与 Wind MCP 一致）：
- 上交所/深交所挂牌指数：``.SH`` / ``.SZ``（如 000001.SH、399001.SZ、000300.SH）；
- 中证指数公司编制、非交易所挂牌代码：``.CSI``（如 000919.CSI 300价值、000922.CSI 中证红利）；
- 切勿把中证 ``.CSI`` 写成股票式 ``.SH``，否则 Wind 报「未识别到有效的金融标的」。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
CATALOG_PATH = HERE / "raw" / "index_catalog.json"

# 宽基与风格。申万行业指数见 index_catalog.json。
BENCHMARK_INDEX_META: dict[str, str] = {
    "000001.SH": "上证指数",
    "399001.SZ": "深证成指",
    "399006.SZ": "创业板指",
    "000300.SH": "沪深300",
    "000905.SH": "中证500",
    "000016.SH": "上证50",
    "000852.SH": "中证1000",
    "000688.SH": "科创50",
    "399005.SZ": "中小100",
    "000510.SH": "中证A500",
    # 中证编制 → .CSI（历史误写为 .SH 的需跑 migrate_index_csi_suffix.py）
    "000922.CSI": "中证红利",
    "000919.CSI": "300价值",
    "000991.SH": "全指医药",
    "000998.CSI": "中证TMT",
    "000932.SH": "中证主要消费",
}

# 旧库代码 → 现行元数据代码（仅迁移用；新写入不得再产生左侧键）。
INDEX_SYMBOL_MIGRATIONS: dict[str, str] = {
    "000919.SH": "000919.CSI",
    "000922.SH": "000922.CSI",
    "000998.SH": "000998.CSI",
}


def load_index_catalog() -> dict[str, Any]:
    if not CATALOG_PATH.is_file():
        return {"benchmark": [], "sw_l1": [], "sw_l2": [], "updated_at": None}
    return json.loads(CATALOG_PATH.read_text(encoding="utf-8-sig"))


def load_index_meta() -> dict[str, str]:
    out = dict(BENCHMARK_INDEX_META)
    cat = load_index_catalog()
    for tier in ("sw_l1", "sw_l2"):
        for row in cat.get(tier) or []:
            sym = str(row.get("symbol") or "").strip().upper()
            name = str(row.get("name") or sym).strip()
            if sym:
                out[sym] = name
    return out


def index_industry_fields(symbol: str) -> tuple[str, str, str, str]:
    """指数在 dim_instrument 上的申万标签（行业指数填层级名称，宽基留空）。"""
    sym = symbol.strip().upper()
    cat = load_index_catalog()
    for tier, col_l1, col_l2 in (
        ("sw_l1", "name", ""),
        ("sw_l2", "", "name"),
    ):
        for row in cat.get(tier) or []:
            if str(row.get("symbol", "")).upper() != sym:
                continue
            label = str(row.get("name") or "").removeprefix("申万").strip()
            if tier == "sw_l1":
                return ("", label, "", "")
            parent = str(row.get("parent_l1_name") or "").strip()
            return ("", parent, label, "")
    return ("", "", "", "")


# 兼容旧 import：运行时合并目录，不是固定 15 条。
INDEX_META = load_index_meta()
