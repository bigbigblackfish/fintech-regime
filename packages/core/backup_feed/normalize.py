"""代码归一化（docs/17 §3.5，硬约束 C2）。

三家公开源的代码格式互不相同，且都不同于库内标准 000001.SZ / 600036.SH：
- 腾讯 / 新浪：sz000001 / sh600519
- 东财 secid：0.000001（深）/ 1.600519（沪）
- 库内标准：000001.SZ / 600519.SH

★ 实测发现的真实碰撞（docs/17 §3.5）：沪深300、中证500 在沪、深两所各有一个代码
  且数值完全相同（sh000300 与 sz399300）。若两个都入库，会在 ods.market_bar 产生
  同一标的的双份行，直接污染 dws.daily_features 的横截面因子。
  因此这里内置指数别名表，把深所镜像代码收敛到库内已用的沪所代码。
  P0 阶段只收录实测核对过的两条；新增别名必须先人工核对全量池子再进这张表。
"""
from __future__ import annotations

import re

# 深所镜像指数 → 库内已用的沪所主代码。两条均经 2026-10-08 实测核对（收盘完全一致）。
INDEX_ALIAS: dict[str, str] = {
    "399300.SZ": "000300.SH",  # 沪深300
    "399905.SZ": "000905.SH",  # 中证500
}

_TENCENT_SINA = re.compile(r"^(?:s_)?(sh|sz)(\d{6})$")
_EASTMONEY = re.compile(r"^([01])\.(\d{6})$")
_STD = re.compile(r"^(\d{6})\.(SH|SZ)$")


class SymbolError(ValueError):
    """无法归一化的源代码。拒绝入库，避免把新口径写进库。"""


def to_std_symbol(raw: str) -> str:
    """任意源代码 → 库内标准 000001.SZ / 600519.SH，并应用指数别名表。"""
    text = str(raw).strip()
    if not text:
        raise SymbolError("代码为空")

    m = _STD.match(text.upper())
    if m:
        std = f"{m.group(1)}.{m.group(2)}"
        return INDEX_ALIAS.get(std, std)

    m = _TENCENT_SINA.match(text.lower())
    if m:
        digits, suffix = m.group(2), m.group(1).upper()
        std = f"{digits}.{suffix}"
        return INDEX_ALIAS.get(std, std)

    m = _EASTMONEY.match(text)
    if m:
        # 东财 secid：1=沪市，0=深市
        digits, suffix = m.group(2), "SH" if m.group(1) == "1" else "SZ"
        std = f"{digits}.{suffix}"
        return INDEX_ALIAS.get(std, std)

    raise SymbolError(f"无法归一化的代码: {raw!r}")


def to_tencent_code(std_symbol: str) -> str:
    """000001.SZ → sz000001。腾讯与新浪共用这套前缀写法。"""
    m = _STD.match(std_symbol.upper())
    if not m:
        raise SymbolError(f"不是标准代码: {std_symbol!r}")
    return f"{m.group(2).lower()}{m.group(1)}"


def to_sina_code(std_symbol: str) -> str:
    """新浪历史K线用 sh600519 / sz000001，与腾讯同构。"""
    return to_tencent_code(std_symbol)