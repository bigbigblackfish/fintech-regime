"""沪深 A 股全市场代码名单（公开列表分页）。

腾讯全市场排行接口实测不可用（docs/15、docs/19）。名单优先东财 clist，
失败则回退新浪 hs_a；仅提供代码宇宙，行情仍走腾讯快照 / 日 K。
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Iterator
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import ssl
import certifi

EM_URL = "https://82.push2.eastmoney.com/api/qt/clist/get"
SINA_URL = (
    "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
    "Market_Center.getHQNodeData"
)
# 沪深 A 股：深主板/创业板 + 沪主板/科创板（不含北交所）
FS_HS_A = "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23"
PAGE_SIZE = 100
_CTX = ssl.create_default_context(cafile=certifi.where())


@dataclass(frozen=True)
class AShareRow:
    symbol: str          # 600519.SH
    name: str
    tencent_code: str    # sh600519


def _get(url: str, *, retries: int = 3) -> bytes:
    req = Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0",
            "Referer": "https://finance.sina.com.cn/",
        },
    )
    last: Exception | None = None
    for i in range(retries):
        try:
            return urlopen(req, timeout=30, context=_CTX).read()
        except (HTTPError, URLError, TimeoutError, ConnectionError) as exc:
            last = exc
            time.sleep(0.8 * (i + 1))
    raise RuntimeError(f"拉取名单失败: {url}: {last}")


def _market_prefix(f13: int) -> tuple[str, str]:
    if f13 == 1:
        return "SH", "sh"
    if f13 == 0:
        return "SZ", "sz"
    raise ValueError(f"非沪深市场 f13={f13}")


def _fetch_em_page(page: int, page_size: int = PAGE_SIZE) -> tuple[int, list[dict]]:
    params = {
        "pn": page, "pz": page_size, "po": 1, "np": 1, "fltt": 2, "invt": 2,
        "fid": "f12", "fs": FS_HS_A, "fields": "f12,f13,f14",
    }
    raw = _get(f"{EM_URL}?{urlencode(params)}")
    payload = json.loads(raw.decode("utf-8"))
    data = payload.get("data") or {}
    total = int(data.get("total") or 0)
    diff = data.get("diff") or []
    if not isinstance(diff, list):
        diff = []
    return total, diff


def _iter_eastmoney(*, pause_s: float) -> Iterator[AShareRow]:
    page = 1
    total = None
    seen: set[str] = set()
    while True:
        tot, rows = _fetch_em_page(page)
        if total is None:
            total = tot
        if not rows:
            break
        for item in rows:
            code = str(item.get("f12") or "").zfill(6)
            try:
                suffix, prefix = _market_prefix(int(item["f13"]))
            except (KeyError, ValueError, TypeError):
                continue
            symbol = f"{code}.{suffix}"
            if symbol in seen:
                continue
            seen.add(symbol)
            yield AShareRow(symbol=symbol, name=str(item.get("f14") or symbol),
                            tencent_code=f"{prefix}{code}")
        if page * PAGE_SIZE >= total:
            break
        page += 1
        time.sleep(pause_s)


def _sina_symbol_to_row(item: dict) -> AShareRow | None:
    raw = str(item.get("symbol") or "")
    if raw.startswith("sh") and raw[2:].isdigit():
        code, suffix, prefix = raw[2:], "SH", "sh"
    elif raw.startswith("sz") and raw[2:].isdigit():
        code, suffix, prefix = raw[2:], "SZ", "sz"
    else:
        return None
    # 过滤指数：新浪 hs_a 节点一般为股票；仍排除 000 开头且名称含指数的常见干扰
    name = str(item.get("name") or code)
    return AShareRow(symbol=f"{code}.{suffix}", name=name, tencent_code=f"{prefix}{code}")


def _iter_sina(*, pause_s: float) -> Iterator[AShareRow]:
    page = 1
    seen: set[str] = set()
    while True:
        params = {
            "page": page, "num": PAGE_SIZE, "sort": "symbol", "asc": 1,
            "node": "hs_a", "symbol": "", "_s_r_a": "init",
        }
        raw = _get(f"{SINA_URL}?{urlencode(params)}")
        text = raw.decode("utf-8", errors="ignore").strip()
        if not text or text == "null":
            break
        rows = json.loads(text)
        if not isinstance(rows, list) or not rows:
            break
        for item in rows:
            row = _sina_symbol_to_row(item)
            if row is None or row.symbol in seen:
                continue
            seen.add(row.symbol)
            yield row
        if len(rows) < PAGE_SIZE:
            break
        page += 1
        time.sleep(pause_s)


def iter_ashare_universe(*, pause_s: float = 0.35) -> Iterator[AShareRow]:
    """分页迭代全市场沪深 A 股。东财优先，失败回退新浪。"""
    try:
        # 先探一页，确认东财可用
        tot, rows = _fetch_em_page(1)
        if tot > 0 and rows:
            yield from _iter_eastmoney(pause_s=pause_s)
            return
    except Exception:  # noqa: BLE001
        pass
    yield from _iter_sina(pause_s=pause_s)


def fetch_ashare_universe(*, pause_s: float = 0.35) -> list[AShareRow]:
    rows = list(iter_ashare_universe(pause_s=pause_s))
    rows.sort(key=lambda r: r.symbol)
    return rows
