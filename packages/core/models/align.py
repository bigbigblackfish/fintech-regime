"""五层标签的描述性对齐。同向占比不是分类准确率。"""
from __future__ import annotations


def pair_agreement(left: list[int], right: list[int]) -> dict:
    """两边都非 0 时，符号相同的占比。样本为空则比率为空。"""
    both = [(a, b) for a, b in zip(left, right) if a and b]
    if not both:
        return {"n": 0, "rate": None}
    hits = sum(1 for a, b in both if a == b)
    return {"n": len(both), "rate": hits / len(both)}


def equity_sign(label: str) -> int:
    text = "" if label is None else str(label)
    if "牛" in text or text == "BULL":
        return 1
    if "熊" in text or text == "BEAR":
        return -1
    return 0


def fx_sign(change: float | None) -> int:
    """美元兑人民币上行记为 -1，表示人民币偏弱，与权益牛市不同向。"""
    if change is None:
        return 0
    if change >= 0.002:
        return -1
    if change <= -0.002:
        return 1
    return 0


def bond_sign(spread: float | None, percentile: float | None) -> int:
    if spread is None:
        return 0
    if spread < 0:
        return -1
    if percentile is not None and percentile >= 60:
        return 1
    return 0


def commodity_sign(percentile: float | None) -> int:
    if percentile is None:
        return 0
    if percentile >= 60:
        return 1
    if percentile <= 40:
        return -1
    return 0


def macro_sign(value: float | None) -> int:
    if value is None:
        return 0
    if value >= 50:
        return 1
    return -1
