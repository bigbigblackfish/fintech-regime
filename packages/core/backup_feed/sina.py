"""新浪行情 K 线源（D1 第一备源，docs/16 §2.2）。

2026-10-08 实测要点：
- 必须带 Referer: https://finance.sina.com.cn，否则空响应/403；
- 返回 UTF-8 JSON：[{day, open, high, low, close, volume}]，字段名显式，顺序无坑；
- volume 单位是股（实测 000001.SZ 2026-09-30 为 104535745，与主表完全一致），不换算；
- 不含成交额，amount 记 0。
"""
from __future__ import annotations

from datetime import date, timedelta
from urllib.parse import quote

from .base import AssetSpec, BackupSource, SourceHealth
from .normalize import to_sina_code
from .tencent import TencentUnsupportedAsset

KLINE_URL = ("https://quotes.sina.cn/cn/api/json_v2.php/"
             "CN_MarketDataService.getKLineData")
HEADERS = {"Referer": "https://finance.sina.com.cn"}


class SinaKlineSource(BackupSource):
    key = "sina"

    def _datalen_for(self, spec: AssetSpec) -> int:
        if spec.start is None:
            return 30
        span = (spec.end - spec.start).days
        return min(int(span * 0.8) + 30, 400)

    def fetch(self, spec: AssetSpec) -> list[dict]:
        if spec.asset_type != "EQUITY":
            raise TencentUnsupportedAsset(
                f"新浪备源 P1 只覆盖 EQUITY，{spec.symbol} 是 {spec.asset_type}")
        code = to_sina_code(spec.symbol)
        datalen = self._datalen_for(spec)
        url = (f"{KLINE_URL}?symbol={quote(code)}&scale=240&ma=no&datalen={datalen}")
        payload = self.client.get_json(url, headers=HEADERS)
        if not isinstance(payload, list):
            raise ValueError(f"新浪K线响应不是数组: {code}")
        if not payload:
            raise ValueError(f"新浪K线返回 0 行: {code}")
        out: list[dict] = []
        for row in payload:
            trade = date.fromisoformat(str(row["day"])[:10])
            if spec.start is not None and trade < spec.start:
                continue
            if trade > spec.end:
                continue
            out.append({
                "trade_date": trade,
                "open": float(row["open"]),
                "high": float(row["high"]),
                "low": float(row["low"]),
                "close": float(row["close"]),
                "volume": float(row["volume"]),  # 新浪直接给股数，实测与主表一致
                "amount": 0.0,
            })
        return out

    def health(self) -> SourceHealth:
        from .normalize import to_std_symbol
        probe = AssetSpec(symbol=to_std_symbol("sz000001"), asset_type="EQUITY",
                          end=date.today(), start=date.today() - timedelta(days=7))
        try:
            rows = self.fetch(probe)
        except Exception as exc:  # noqa: BLE001
            return SourceHealth(False, repr(exc))
        return SourceHealth(True, f"probe {len(rows)} rows")