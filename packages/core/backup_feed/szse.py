"""深交所交易日历（D7 备源，docs/16 §8）。

唯一可用源：www.szse.cn monthList 接口返回整月日历（含非交易日），
jybz=1 为交易日。缺 User-Agent 会 403；带错误 Referer 也会 403。

⚠️ 只覆盖 A 股交易日。商品（伦敦金/布伦特/LME 铜）走独立日历，
   该口径未验证（docs/17 §1.5），跨资产补数不得用本类。
   库内 dim_calendar 停在 2026-09-30，作增量基准时必须用本源在线核实。
"""
from __future__ import annotations

import urllib.parse
from datetime import date
from typing import Optional

from .base import BackupSource, SourceHealth

MONTH_URL = "https://www.szse.cn/api/report/exchange/onepersistenthour/monthList"
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 Chrome/140.0 Safari/537.36"}


def _months_between(start: date, end: date) -> list[str]:
    months = []
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        months.append(f"{y:04d}-{m:02d}")
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return months


class SzseCalendarSource(BackupSource):
    key = "szse"

    def month_days(self, month: str) -> list[dict]:
        """整月日历：[{date, is_trading}]，按日期升序。month 格式 YYYY-MM。"""
        url = f"{MONTH_URL}?month={urllib.parse.quote(month)}&random=0.5"
        payload = self.client.get_json(url, headers=UA)
        rows = payload.get("data") or []
        out = []
        for item in rows:
            out.append({
                "date": date.fromisoformat(str(item["jyrq"])[:10]),
                "is_trading": str(item.get("jybz")) == "1",
            })
        return sorted(out, key=lambda r: r["date"])

    def month_trading_days(self, month: str) -> list[date]:
        return [r["date"] for r in self.month_days(month) if r["is_trading"]]

    def trading_days(self, start: date, end: date) -> list[date]:
        """区间内的 A 股交易日（含端点）。月份跨年未压测过，逐月取并集。"""
        days: dict[date, date] = {}
        for month in _months_between(start, end):
            for d in self.month_trading_days(month):
                if start <= d <= end:
                    days[d] = d
        return sorted(days)

    # ------------------------------------------------- BackupSource 协议
    def fetch(self, spec) -> list[dict]:  # pragma: no cover - 日历源不走行情协议
        raise NotImplementedError("日历源不产出行情行，请用 trading_days()")

    def health(self, *, probe_month: Optional[str] = None) -> SourceHealth:
        from datetime import date as _d
        month = probe_month or f"{_d.today():%Y-%m}"
        try:
            days = self.month_trading_days(month)
        except Exception as exc:  # noqa: BLE001 - 探活就是要把失败带出去
            return SourceHealth(False, repr(exc))
        return SourceHealth(True, f"{month} 交易日 {len(days)} 天")