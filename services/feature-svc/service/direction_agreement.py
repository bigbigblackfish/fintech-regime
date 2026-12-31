"""规则基线与 HMM 的方向粗配对。

一致率 = 基线为牛或熊、且 HMM 标签以同一方向开头的天数 / 基线为牛或熊的天数。
震荡、压力即使字面相同也不进入分子或分母。分子若统计全部同向日，比率会超过 1。
"""
from __future__ import annotations

_DIRECTIONAL = ("牛市", "熊市")


def direction_counts(pairs: list[tuple[str, str]]) -> tuple[int, int]:
    """返回 (牛熊日里的同向天数, 牛熊日天数)。pairs 已是中文基线标签与 HMM 标签。"""
    bull_bear = [(base, hmm) for base, hmm in pairs if base in _DIRECTIONAL]
    agree = sum(1 for base, hmm in bull_bear if str(hmm).startswith(base))
    return agree, len(bull_bear)


def direction_agreement_rate(pairs: list[tuple[str, str]]) -> float | None:
    agree, n_bull_bear = direction_counts(pairs)
    if not n_bull_bear:
        return None
    return round(agree / n_bull_bear, 4)
