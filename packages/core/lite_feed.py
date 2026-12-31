"""一屏看板公开源解析。

口径与 dashboard/数据采集手册.md 对齐，只覆盖应用一屏要入库的序列。
拉取走 curl 子进程：本机 Python TLS 指纹会被新浪、FRED 拒绝。
解析函数不访问网络，单测注入文本即可。
"""
from __future__ import annotations

import json
import re
import subprocess
import time
from datetime import date, datetime, time as dtime
from typing import Callable
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Shanghai")
CN_CLOSE = dtime(15, 5)

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
FRED_UA = "MacroDashboard/1.0 (public-data fetch)"
SINA_REFERER = {"Referer": "https://finance.sina.com.cn"}

HS300_DEPTH = 250
BOND_DEPTH = 250
FRED_DEPTH = 250
FUTURES_DEPTH = 520

GetFn = Callable[..., str]


def _float(value) -> float | None:
    if value is None or value == "":
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if num != num:
        return None
    return num


def curl_text(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    encoding: str = "utf-8",
    user_agent: str | None = None,
    timeout: int = 20,
    retries: int = 2,
) -> str:
    """curl 拉取文本。失败指数退避后抛出 RuntimeError。"""
    cmd = ["curl", "-sS", "--compressed", "-m", str(timeout)]
    cmd += ["-A", user_agent or BROWSER_UA]
    for key, value in (headers or {}).items():
        cmd += ["-H", f"{key}: {value}"]
    cmd.append(url)
    last = "无响应"
    for attempt in range(retries + 1):
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=timeout + 8)
            if proc.returncode == 0 and proc.stdout:
                return proc.stdout.decode(encoding, errors="ignore")
            err = proc.stderr.decode("utf-8", errors="ignore")[:180]
            last = f"rc={proc.returncode} {err}"
        except Exception as exc:  # noqa: BLE001
            last = f"{type(exc).__name__}: {exc}"
        if attempt < retries:
            time.sleep(0.5 * (attempt + 1))
    raise RuntimeError(f"GET failed: {url} | {last}")


def parse_tencent_kline(text: str, symbol: str, *, limit: int = HS300_DEPTH) -> list[dict]:
    """腾讯日 K。行序为日期、开、收、高、低、量。"""
    payload = json.loads(text)
    node = (payload.get("data") or {}).get(symbol) or {}
    rows = node.get("qfqday") or node.get("day") or []
    out: list[dict] = []
    for row in rows:
        if not row or len(row) < 3:
            continue
        close = _float(row[2])
        day = str(row[0])[:10]
        if close is None or len(day) != 10:
            continue
        open_ = _float(row[1]) or close
        high = _float(row[3]) if len(row) > 3 else close
        low = _float(row[4]) if len(row) > 4 else close
        volume = _float(row[5]) if len(row) > 5 else 0.0
        out.append({
            "d": day,
            "o": open_,
            "h": high or close,
            "l": low or close,
            "c": close,
            "v": volume or 0.0,
        })
    return out[-limit:]


def parse_sina_bond(text: str, *, limit: int = BOND_DEPTH) -> list[dict]:
    data = (json.loads(text).get("result") or {}).get("data") or []
    out: list[dict] = []
    for row in data:
        close = _float(row.get("c"))
        day = str(row.get("d") or "")[:10]
        if close is None or len(day) != 10:
            continue
        out.append({"d": day, "c": close})
    return out[-limit:]


def parse_fred_csv(text: str, *, limit: int = FRED_DEPTH) -> list[dict]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if lines and not re.match(r"\d{4}-\d{2}-\d{2}", lines[0].split(",")[0]):
        lines = lines[1:]
    out: list[dict] = []
    for line in lines:
        parts = line.split(",")
        if len(parts) < 2 or parts[1] in (".", ""):
            continue
        close = _float(parts[1])
        day = parts[0][:10]
        if close is None or len(day) != 10:
            continue
        out.append({"d": day, "c": close})
    return out[-limit:]


def parse_sina_futures(text: str, *, limit: int = FUTURES_DEPTH) -> list[dict]:
    raw = text.strip()
    matched = re.search(r"(\[.*\])", raw, re.S)
    payload = matched.group(1) if matched else raw
    rows = json.loads(payload)
    out: list[dict] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        close = _float(row.get("close", row.get("c")))
        day = str(row.get("date") or row.get("d") or "")[:10]
        if close is None or len(day) != 10:
            continue
        open_ = _float(row.get("open", row.get("o"))) or close
        high = _float(row.get("high", row.get("h"))) or close
        low = _float(row.get("low", row.get("l"))) or close
        out.append({"d": day, "o": open_, "h": high, "l": low, "c": close, "v": 0.0})
    return out[-limit:]


def parse_sina_snapshot_fields(code: str, fields: list[str]) -> dict | None:
    """新浪快照字段索引见数据采集手册 §4.1.2。"""
    try:
        if code.startswith("fx_s"):
            last = float(fields[1])
            prev_raw = fields[8] if len(fields) > 8 else ""
            prev = float(prev_raw) if prev_raw not in ("", "0.0000") else None
            return {"last": last, "prev": prev}
        if code == "DINIW":
            prev_raw = fields[4] if len(fields) > 4 else ""
            prev = float(prev_raw) if prev_raw else None
            return {"last": float(fields[1]), "prev": prev}
    except (IndexError, TypeError, ValueError):
        return None
    return None


def parse_sina_hq(text: str) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for line in text.replace("\r", "").split("\n"):
        matched = re.match(r'var hq_str_(\w+)="(.*)";', line.strip())
        if not matched or not matched.group(2):
            continue
        code = matched.group(1)
        parsed = parse_sina_snapshot_fields(code, matched.group(2).split(","))
        if parsed and parsed.get("last") is not None:
            out[code] = parsed
    return out


def parse_danjuan_valuation(text: str) -> dict | None:
    """蛋卷字段名 yeild / bond_yeild 按源侧原样读取，不要改拼写。"""
    data = json.loads(text).get("data") or {}
    pe = _float(data.get("pe"))
    if not data or pe is None or pe <= 0:
        return None
    return {
        "pe": pe,
        "pb": _float(data.get("pb")),
        "pe_percentile": _float(data.get("pe_percentile")),
        "pb_percentile": _float(data.get("pb_percentile")),
        "roe": _float(data.get("roe")),
        "div_yield": _float(data.get("yeild")),
        "bond_yield": _float(data.get("bond_yeild")),
        "ts": data.get("ts"),
    }


def valuation_trade_date(ts, now: datetime) -> date | None:
    """把蛋卷 ts 收成上海日期。没有可用日期时不猜测当天。"""
    if isinstance(now, datetime) and now.tzinfo is None:
        now = now.replace(tzinfo=TZ)
    if ts is None or ts == "":
        return None
    if isinstance(ts, (int, float)) or (isinstance(ts, str) and str(ts).isdigit()):
        num = float(ts)
        seconds = num / 1000.0 if num > 10_000_000_000 else num
        return datetime.fromtimestamp(seconds, TZ).date()
    text = str(ts)[:10]
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def drop_open_cn_session(rows: list[dict], now: datetime) -> list[dict]:
    """上海时间 15:05 之前丢掉当日，避免盘中价被幂等规则锁死。"""
    local = now if now.tzinfo is not None else now.replace(tzinfo=TZ)
    local = local.astimezone(TZ)
    if local.time() >= CN_CLOSE:
        return list(rows)
    today = local.date().isoformat()
    return [row for row in rows if str(row.get("d") or "")[:10] != today]


def fetch_hs300(get: GetFn = curl_text, *, depth: int = HS300_DEPTH) -> list[dict]:
    url = (
        "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
        f"?param=sh000300,day,,,{depth + 40},qfq"
    )
    return parse_tencent_kline(get(url, encoding="utf-8"), "sh000300", limit=depth)


def fetch_sina_bond(symbol: str, get: GetFn = curl_text, *, depth: int = BOND_DEPTH) -> list[dict]:
    url = f"https://bond.finance.sina.com.cn/hq/gb/daily?symbol={symbol}"
    return parse_sina_bond(get(url, headers=SINA_REFERER), limit=depth)


def fetch_fred(series_id: str, get: GetFn = curl_text, *, depth: int = FRED_DEPTH) -> list[dict]:
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
    return parse_fred_csv(get(url, user_agent=FRED_UA), limit=depth)


def fetch_futures(symbol: str, get: GetFn = curl_text, *, depth: int = FUTURES_DEPTH) -> list[dict]:
    url = (
        "https://stock2.finance.sina.com.cn/futures/api/jsonp.php/var%20_x=/"
        f"GlobalFuturesService.getGlobalFuturesDailyKLine?symbol={symbol}"
    )
    return parse_sina_futures(get(url, headers=SINA_REFERER), limit=depth)


def fetch_fx_snapshots(get: GetFn = curl_text) -> dict[str, dict]:
    url = "https://hq.sinajs.cn/list=DINIW,fx_susdcny,fx_susdjpy"
    return parse_sina_hq(get(url, headers=SINA_REFERER, encoding="gbk"))


def fetch_hs300_valuation(get: GetFn = curl_text) -> dict | None:
    url = "https://danjuanfunds.com/djapi/index_eva/detail/SH000300"
    return parse_danjuan_valuation(get(url, encoding="utf-8"))
