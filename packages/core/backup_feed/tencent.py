"""腾讯行情 K 线源（D1 主备源，docs/15 §3、docs/16 §2.1）。

2026-10-08 实测要点（全部已在线核对）：
- web.ifzq.gtimg.cn 返回 UTF-8 JSON；行序为 [日期, 开, 收, 高, 低, 量]，
  收盘在第二位，与常见 OHLC 顺序不同；
- 复权参数留空（尾参为空）得到不复权 day 序列，与主链路 MCP 的不复权口径一致；
  请求 qfq 会拿前复权价，除权个股与主表 raw close 对不上，禁止用；
- 返回 key 须按 qfqday → day 顺序回退（个股复权序列叫 qfqday，指数/债券叫 day）；
- volume 单位为手，主表口径是股（实测 000001.SZ：腾讯 1045357 手 vs 主表 104535745 股），
  因此 A 股个股需 ×100（腾讯按手取整，误差 ≤99 股，相对误差约 1e-6）；
- 显式传开始/结束日期时当日行可能缺席（实测 qfq+日期组合丢 10-08 行），
  因此只用 count 参数取最新 N 根，区间过滤在本地做；
- 成交额 K 线行里没有，qt 快照里的「收盘/量(手)/成交额(元)」斜杠字段可反推当日额，
  仅对最新交易日有效，历史日 amount 记 0（docs/17 §4.3 的已知字段缺口）。
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from .base import AssetSpec, BackupSource, SourceHealth
from .normalize import SymbolError, to_tencent_code

KLINE_URL = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
MAX_COUNT = 400
_SLASH_FIELD = re.compile(r"^\d+(?:\.\d+)?/\d+/\d+$")


class TencentUnsupportedAsset(ValueError):
    """P1 只覆盖 A 股个股；指数/跨资产的单位与复权口径未验证，先拒绝。"""


class TencentKlineSource(BackupSource):
    key = "tencent"

    def _count_for(self, spec: AssetSpec) -> int:
        if spec.start is None:
            return 30
        span = (spec.end - spec.start).days
        return min(int(span * 0.8) + 30, MAX_COUNT)

    def fetch(self, spec: AssetSpec) -> list[dict]:
        if spec.asset_type != "EQUITY":
            raise TencentUnsupportedAsset(
                f"腾讯备源 P1 只覆盖 EQUITY，{spec.symbol} 是 {spec.asset_type}")
        code = to_tencent_code(spec.symbol)
        url = f"{KLINE_URL}?param={code},day,,,{self._count_for(spec)},"
        payload = self.client.get_json(url)
        node = (payload.get("data") or {}).get(code)
        if not isinstance(node, dict):
            raise ValueError(f"腾讯K线响应缺少 {code}，疑似代码失效（静默丢弃）")
        rows = node.get("qfqday") or node.get("day")
        if not rows:
            raise ValueError(f"腾讯K线返回 0 行: {code}")
        # 不做「返回数 == 请求数」断言：count 是上限，新股/停牌返回更少是常态。
        # 防串档由两层保证：窗口过滤后缺行会在采集脚本里逐日核对并告警；
        # 美股退化响应（200 但只有 2 行 2011 脏数据）类问题由 quality 闸挡。

        last_close = float(rows[-1][2])
        amount = self._amount_from_qt(node.get("qt", {}).get(code), last_close)

        out: list[dict] = []
        for row in rows:
            trade = date.fromisoformat(str(row[0])[:10])
            if spec.start is not None and trade < spec.start:
                continue
            if trade > spec.end:
                continue
            out.append({
                "trade_date": trade,
                "open": float(row[1]),
                "close": float(row[2]),
                "high": float(row[3]),
                "low": float(row[4]),
                # 手 → 股（主表口径）。腾讯按手取整，误差 ≤99 股。
                "volume": round(float(row[5]) * 100),
                # 只有区间末日（=最新交易日）能从 qt 快照反推成交额，历史日为 0。
                "amount": amount if (amount and trade == spec.end) else 0.0,
            })
        return out

    @staticmethod
    def _amount_from_qt(qt_fields, last_close: float) -> float:
        """从快照的「收盘/量(手)/成交额(元)」斜杠字段反推当日成交额。

        快照只有最新交易日一份，且字段无官方契约，所以：
        - 找不到斜杠字段 → 0；
        - 斜杠字段里的收盘与 K 线末日收盘不一致（>0.02 元差）→ 0，宁缺毋错。
        """
        if not qt_fields:
            return 0.0
        for raw in qt_fields:
            if not isinstance(raw, str) or not _SLASH_FIELD.match(raw):
                continue
            parts = raw.split("/")
            try:
                snap_close = float(parts[0])
                amount = float(parts[2])
            except ValueError:
                continue
            if abs(snap_close - last_close) <= 0.02:
                return amount
        return 0.0

    def health(self) -> SourceHealth:
        from .normalize import to_std_symbol
        probe = AssetSpec(symbol=to_std_symbol("sz000001"), asset_type="EQUITY",
                          end=date.today(), start=date.today() - timedelta(days=7))
        try:
            rows = self.fetch(probe)
        except Exception as exc:  # noqa: BLE001
            return SourceHealth(False, repr(exc))
        return SourceHealth(True, f"probe {len(rows)} rows")