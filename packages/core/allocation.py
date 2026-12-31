"""按市场状态给出方向和权益、防御权重。

使用对象是投资分析人员与研究人员。输出状态、方向，并写明规则依据。
输入只能是股票状态代码。联合模型版本不进入这里。
"""
from __future__ import annotations

_WEIGHTS = {
    "BULL": (0.80, 0.20),
    "RANGE": (0.50, 0.50),
    "BEAR": (0.20, 0.80),
}

_DIRECTION = {
    "BULL": "看多",
    "RANGE": "中性",
    "BEAR": "看空",
}


def allocation_accepts(model_version: str) -> bool:
    return not str(model_version or "").startswith("hmm-cross-")


def allocation_hint(regime: str) -> dict:
    key = regime if regime in _WEIGHTS else "RANGE"
    equity, defensive = _WEIGHTS[key]
    direction = _DIRECTION[key]
    return {
        "audience": "投资分析人员与研究人员",
        "regime": key,
        "direction": direction,
        "equity_weight": equity,
        "defensive_weight": defensive,
        "method": "regime-rule-v1",
        "basis": (
            f"状态 {key} 按规则 regime-rule-v1 判为{direction}。"
            f"权益权重 {equity:.2f}，防御权重 {defensive:.2f}。"
        ),
    }
