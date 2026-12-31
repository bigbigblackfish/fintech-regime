"""腾讯外盘 / 汇率快照源（docs/16 §2.4 思路 + 2026-10-08 实测，P2-D1 跨资产）。

接口：https://qt.gtimg.cn/q=hf_OIL,hf_GC,hf_CAD,whUSDCNY （GBK 编码）。

两种行格式（实测样本 2026-10-08 22:50）：
- hf_ 外盘（逗号分隔）：
    105.28,5.07,105.25,105.26,105.48,100.76,22:50:03,100.20,101.03,0,3,2,2026-10-08
    下标 0=现价 1=涨跌幅% 2=买价 3=卖价 4=最高 5=最低 6=时间 7=昨结 8=开盘 12=日期
- wh_ 汇率（波浪号分隔）：
    310~美元人民币~USDCNY~6.7023~0~20261008225027~6.7050~6.7017~...
    下标 3=现价 5=时间戳(YYYYMMDDHHMMSS) 6=昨收 7=开盘；无可靠高低价。

★ 诚实边界（全部写进 CROSSASSET_MAP 的 caveat，行进影子表带
  FLAG_APPROX_PROXY，不做自动提升）：
- hf_GC 是 COMEX 纽约**期金**，主链 1330025173 是伦敦金**现货**（基差小但口径不同）；
- hf_OIL 是 ICE 布伦特**期货**，主链 1085340045 是布伦特现货（口径不同）；
- hf_CAD 是伦铜（与 LME 现货 1030120001 高度贴合，实测差 0.004%，但仍非同一口径）；
- whUSDCNY 是在岸**市场价**，主链 110253785 是央行**中间价**（语义不同）；
- 中债国债收益率（600020005/600020009）腾讯无对应接口 → 无备源，拒绝。

快照只能给「源侧最新一天」（下标 12 的日期），**补不了历史缺口**；
快照采集时外盘尚未收线，close 是采集时刻价而非官方收盘 —— 这两条
都如实写进批次 message，不假装是完整日线。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Optional

from .http import HttpClient

SNAP_URL = "https://qt.gtimg.cn/q={codes}"
_LINE_RE = re.compile(r'v_(\w+)="([^"]*)";?')


@dataclass(frozen=True)
class SnapshotRow:
    code: str
    price: float
    open: float
    high: float
    low: float
    prev_close: float
    trade_date: date
    snap_time: str


@dataclass(frozen=True)
class CrossAssetMapping:
    """主链 JY 代码 → 腾讯快照代码 + 口径备注。没有备源的填 None。"""

    jy_code: str
    name: str
    unit: str
    tencent_code: Optional[str]
    caveat: str


CROSSASSET_MAP: dict[str, CrossAssetMapping] = {m.jy_code: m for m in [
    CrossAssetMapping("1330025173", "环球:现货价:伦敦黄金:IDC:当期值:日", "USD/oz",
                      "hf_GC", "COMEX纽约期金代理伦敦金现货，基差存在"),
    CrossAssetMapping("1085340045", "欧洲:现货价:布伦特原油:当期值:日", "USD/bbl",
                      "hf_OIL", "ICE布伦特期货代理布伦特现货"),
    CrossAssetMapping("1030120001", "英格兰:伦敦:收盘价:铜:现货(LME)", "USD/ton",
                      "hf_CAD", "腾讯伦铜代理LME铜现货，实测贴近（差0.004%）但非同一口径"),
    CrossAssetMapping("110253785", "汇率中间价:美元兑人民币:期末值:日", "CNY/USD",
                      "whUSDCNY", "在岸市场价代理央行中间价，语义不同"),
    CrossAssetMapping("600020005", "中国:中债国债到期收益率:1年期限:日", "pct",
                      None, "腾讯无中债收益率接口，无备源"),
    CrossAssetMapping("600020009", "中国:中债国债到期收益率:5年期限:日", "pct",
                      None, "腾讯无中债收益率接口，无备源"),
]}


def parse_snapshot_line(code: str, body: str) -> Optional[SnapshotRow]:
    """解析一行腾讯快照。hf_ 与 wh_ 格式不同，分别处理；解析失败返回 None。"""
    body = body.strip()
    if not body:
        return None
    try:
        if code.startswith("hf_"):
            parts = body.split(",")
            price = float(parts[0])
            high = float(parts[4])
            low = float(parts[5])
            prev = float(parts[7])
            open_ = float(parts[8])
            trade_date = date.fromisoformat(parts[12])
            return SnapshotRow(code, price, open_, high, low, prev,
                               trade_date, parts[6])
        if code.startswith("wh"):
            parts = body.split("~")
            price = float(parts[3])
            stamp = parts[5]
            trade_date = date(int(stamp[:4]), int(stamp[4:6]), int(stamp[6:8]))
            prev = float(parts[6])
            open_ = float(parts[7])
            # wh_ 行没有可靠高低价：以现价代替并在 caveat 里说明，不自造高低
            return SnapshotRow(code, price, open_, price, price, prev,
                               trade_date, stamp[8:10] + ":" + stamp[10:12])
    except (IndexError, ValueError):
        return None
    return None


class TencentSnapshotSource:
    key = "tencent_snap"

    def __init__(self, *, client: Optional[HttpClient] = None):
        self.client = client or HttpClient()

    def fetch(self, codes: list[str]) -> dict[str, SnapshotRow]:
        """批量拉快照。返回 {code: SnapshotRow}；失败/缺行的不在返回里。"""
        url = SNAP_URL.format(codes=",".join(codes))
        text = self.client.get_text(url, encoding="gbk")
        out: dict[str, SnapshotRow] = {}
        for m in _LINE_RE.finditer(text):
            row = parse_snapshot_line(m.group(1), m.group(2))
            if row is not None:
                out[m.group(1)] = row
        return out

    def health(self) -> bool:
        try:
            return "hf_OIL" in self.fetch(["hf_OIL"])
        except Exception:  # noqa: BLE001
            return False


def snapshot_to_bar(mapping: CrossAssetMapping, snap: SnapshotRow) -> dict:
    """快照 → 统一行格式（volume/amount 无快照口径，记 0 不猜）。"""
    return {
        "trade_date": snap.trade_date,
        "open": snap.open,
        "high": snap.high,
        "low": snap.low,
        "close": snap.price,
        "volume": 0,
        "amount": 0,
        "prev_close": snap.prev_close,
        "snap_time": snap.snap_time,
        "caveat": mapping.caveat,
    }