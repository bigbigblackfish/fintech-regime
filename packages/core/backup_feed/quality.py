"""质量闸：防「HTTP 200 但数据错误」的静默失效（docs/17 §3.6）。

实测案例（docs/16）：
- 研报 stockCode 参数被服务端忽略，返回别家标的 → 必须断言归属；
- 腾讯美股不带交易所后缀，HTTP 200 但只返回 2 行 2011 年脏数据 → 必须断言行数；
- 东财宏观给了值但无发布日 → available_at 非空，否则拒收。

原则：不通过校验的行可进影子表（记 quality_flags）但不进主表。
"""
from __future__ import annotations

import math
from datetime import date, datetime
from typing import Any, Optional

# 与 packages/core/udm.py Bar.quality_flags 的位定义一致
FLAG_MISSING_PRICE = 1   # bit0 缺价
FLAG_DUPLICATE = 2       # bit1 重复
FLAG_OUT_OF_RANGE = 4   # bit2 越界（高低开收不自洽）
FLAG_LATE = 8            # bit3 迟到 / 时点不成立
# P2 新增（跨资产快照）：口径近似 —— 期货代理现货 / 市场价代理中间价。
# 例：hf_GC 是 COMEX 期金，主链 1330025173 是伦敦金现货；基差虽小但口径不同。
# 带此位的行进影子表留档，promote_backup.py 的自动白名单（flags=0）不会提升，
# 是否提升必须人工确认基差后另行决策，不在代码里默认放行。
FLAG_APPROX_PROXY = 16   # bit4 近似口径（代理序列）


def _num(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def validate_bar(row: dict) -> tuple[int, str]:
    """校验一条日频行情（trade_date / open / high / low / close / volume）。

    返回 (quality_flags, reason)。flags 为 0 表示通过。
    只标记不丢弃：调用方决定影子表里留档、主表提升时过滤。
    """
    flags = 0
    reasons: list[str] = []

    raw_date = row.get("trade_date") or row.get("date")
    try:
        trade = (raw_date if isinstance(raw_date, date) else date.fromisoformat(str(raw_date)))
    except (TypeError, ValueError):
        return FLAG_MISSING_PRICE, "trade_date 缺失或不可解析"

    prices = {}
    for field in ("open", "high", "low", "close"):
        value = _num(row.get(field))
        if value is None or value <= 0:
            flags |= FLAG_MISSING_PRICE
            reasons.append(f"{field} 缺失或非正数")
        else:
            prices[field] = value

    if not flags:
        o, h, l, c = prices["open"], prices["high"], prices["low"], prices["close"]
        if h < l or not (l <= o <= h) or not (l <= c <= h):
            flags |= FLAG_OUT_OF_RANGE
            reasons.append(f"高低开收不自洽 o={o} h={h} l={l} c={c}")

    volume = _num(row.get("volume"))
    if volume is None or volume < 0:
        flags |= FLAG_OUT_OF_RANGE
        reasons.append(f"volume 异常: {row.get('volume')!r}")

    avail = row.get("available_at")
    if avail is not None:
        avail_dt = avail if isinstance(avail, datetime) else None
        if avail_dt is None:
            try:
                avail_dt = datetime.fromisoformat(str(avail).replace("T", " ")[:19])
            except ValueError:
                avail_dt = None
        if avail_dt is not None and avail_dt.date() < trade:
            flags |= FLAG_LATE
            reasons.append("available_at 早于 trade_date，时点不成立")

    return flags, "; ".join(reasons)


def assert_batch_size(received: int, expected: int, *, tolerance: int = 0, label: str = "") -> None:
    """行数断言：防「参数被静默忽略」类串档（返回条数与请求不符时必须告警）。"""
    if received == 0:
        raise ValueError(f"{label} 返回 0 行，源可能改版或代码失效")
    if expected - received > tolerance:
        raise ValueError(f"{label} 期望 {expected} 行只返回 {received} 行，疑似参数静默失效")