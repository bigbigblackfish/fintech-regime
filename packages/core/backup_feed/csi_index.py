"""三支中证 .CSI 指数的腾讯 K 线取数（备链 csi_index 步复用）。

2026-12-21 实测口径（对齐 docs/15 §3、core/backup_feed/tencent.py）：
- day 序列（指数不涉及复权，尾参留空取不复权）；
- 行序 [日期, 开, 收, 高, 低, 量(手)]；
- 量 ×100 对齐主链股口径（000300.SH 2026-12-17 实测：腾讯 141,736,854 手
  vs 主链 14,173,685,400 股，恰 100 倍）；
- 额仅区间末日可从响应内 qt 快照反推，历史日为 0（与个股备链同一已知缺口）。

清单即口径：只做这三个固定代码，扩展前先验证单位/复权（docs/17 §1.5）。
"""
from __future__ import annotations

from datetime import date

from .http import HttpClient
from .tencent import KLINE_URL, TencentKlineSource

# (腾讯代码, 规范代码, 中文名)
CSI_INDEX: list[tuple[str, str, str]] = [
    ("sh000922", "000922.CSI", "中证红利"),
    ("sh000919", "000919.CSI", "300价值"),
    ("sh000998", "000998.CSI", "中证TMT"),
]

MAX_COUNT = 400


def fetch_csi_kline(client: HttpClient, code: str, start: date, end: date) -> list[dict]:
    """腾讯 day 序列 → 主链口径行，窗口 [start, end] 本地过滤。"""
    span = max((end - start).days, 0)
    count = min(int(span * 0.8) + 30, MAX_COUNT)
    payload = client.get_json(f"{KLINE_URL}?param={code},day,,,{count},")
    node = (payload.get("data") or {}).get(code)
    if not isinstance(node, dict):
        raise ValueError(f"腾讯K线响应缺少 {code}（代码失效）")
    rows = node.get("qfqday") or node.get("day")
    if not rows:
        raise ValueError(f"腾讯K线返回 0 行: {code}")
    last_close = float(rows[-1][2])
    amount = TencentKlineSource._amount_from_qt(node.get("qt", {}).get(code), last_close)
    out: list[dict] = []
    for row in rows:
        trade = date.fromisoformat(str(row[0])[:10])
        if trade < start or trade > end:
            continue
        out.append({
            "trade_date": trade,
            "open": float(row[1]),
            "close": float(row[2]),
            "high": float(row[3]),
            "low": float(row[4]),
            # 手 → 股。指数与个股同口径（000300.SH 实测恰 100 倍）。
            "volume": round(float(row[5]) * 100),
            "amount": amount if (amount and trade == end) else 0.0,
        })
    return out
