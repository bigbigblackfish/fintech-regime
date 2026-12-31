"""把 HMM 的事后语义标签收成赛题的三类状态：牛市、熊市、震荡。"""
from __future__ import annotations


def hmm_label_to_regime(label: str) -> str:
    text = "" if label is None else str(label)
    if "牛" in text:
        return "BULL"
    if "熊" in text:
        return "BEAR"
    return "RANGE"
