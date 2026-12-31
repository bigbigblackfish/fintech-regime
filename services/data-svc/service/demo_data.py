"""在已有库上补齐演示缺口。

不删除、不重灌已经在库的行情，也不写入自动采集队列。
本地文件只用来填补当前还没有的指数、跨资产、宏观和资讯。
"""
from __future__ import annotations

import csv
import os
import threading
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote, urlparse

import pymysql

from core.ch_client import build_client

CH = build_client("ods")
_LOCK = threading.Lock()
_JOB: "Job | None" = None

_INDEX_CODES = {
    "000001.SH", "000016.SH", "000300.SH", "000510.SH", "000688.SH",
    "000852.SH", "000905.SH", "000919.SH", "000922.SH", "000932.SH",
    "000991.SH", "000998.SH", "399001.SZ", "399005.SZ", "399006.SZ",
}
_MACRO_WATCH = ("110166523", "110255493", "110111411", "601280005", "110251401")
_ASSET_OK = {"EQUITY", "INDEX", "FUND", "BOND", "COMMODITY", "FX", "FUTURE"}
_FREQ_OK = {"D", "W", "M", "Q"}
_REL_OK = {"mcp", "statutory_rule", "unknown"}
_CLASS_OK = {"PUBLIC", "INTERNAL", "RESTRICTED"}
_CHANNEL_OK = {"news", "hot_topic", "research", "announcement", "social"}


def data_root() -> Path:
    raw = os.environ.get("REGIME_REALDATA", "").strip()
    return Path(raw) if raw else Path("/workspace/realdata")


def snapshot() -> dict:
    with _LOCK:
        if _JOB is None:
            return {
                "status": "idle",
                "percent": 0,
                "message": "尚未开始。这一步只补当前库里还没有的部分。",
                "steps": [_public_plan(item) for item in _PLAN],
            }
        return _JOB.public()


def start() -> dict | None:
    global _JOB
    with _LOCK:
        if _JOB is not None and _JOB.status == "running":
            return None
        _JOB = Job()
        job = _JOB
    threading.Thread(target=job.run, name="demo-data", daemon=True).start()
    return job.public()


class Step:
    def __init__(self, step_id: str, title: str, explain: str, fn):
        self.id = step_id
        self.title = title
        self.explain = explain
        self.fn = fn
        self.state = "pending"
        self.progress = 0
        self.note = ""

    def public(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "explain": self.explain,
            "state": self.state,
            "progress": self.progress,
            "note": self.note,
        }


class Job:
    def __init__(self):
        self.status = "running"
        self.percent = 0
        self.message = "正在按已有数据补齐缺口"
        self.started_at = _now()
        self.finished_at = ""
        self.steps = [Step(i, t, e, f) for i, t, e, f in _PLAN]

    def public(self) -> dict:
        done = sum(1 for s in self.steps if s.state in {"done", "skipped", "error"})
        percent = self.percent
        if self.status == "running" and self.steps:
            percent = int(done * 100 / len(self.steps))
            running = next((s for s in self.steps if s.state == "running"), None)
            if running is not None:
                percent = min(99, percent + int(running.progress / len(self.steps)))
        return {
            "status": self.status,
            "percent": 100 if self.status in {"done", "partial"} else percent,
            "message": self.message,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "steps": [s.public() for s in self.steps],
        }

    def run(self) -> None:
        for step in self.steps:
            step.state = "running"
            step.progress = 8
            try:
                step.fn(step)
            except Exception as exc:  # noqa: BLE001
                step.state = "error"
                step.progress = 100
                step.note = str(exc)[:500]
            if step.state == "running":
                step.state = "done"
                step.progress = 100
        failed = any(s.state == "error" for s in self.steps)
        self.status = "partial" if failed else "done"
        self.percent = 100
        self.finished_at = _now()
        self.message = "有步骤未完成，已写入的部分都保留" if failed else "数据补齐完成，已有行情未改动"


def _public_plan(item) -> dict:
    step_id, title, explain, _fn = item
    return {
        "id": step_id,
        "title": title,
        "explain": explain,
        "state": "pending",
        "progress": 0,
        "note": "",
    }


def _now() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _root_or_raise() -> Path:
    root = data_root()
    if not root.is_dir():
        raise RuntimeError(f"本地数据包不在 {root}，容器需要挂载 deploy/seed/realdata")
    return root


def _scalar(sql: str) -> int:
    rows = CH.query(sql).result_rows
    if not rows:
        return 0
    return int(rows[0][0] or 0)


def _present(table: str, symbols: list[str]) -> set[str]:
    if not symbols:
        return set()
    lit = ",".join(_q(s) for s in symbols)
    rows = CH.query(
        f"SELECT symbol, count() FROM {table} WHERE symbol IN ({lit}) GROUP BY symbol"
    ).result_rows
    return {str(r[0]) for r in rows if int(r[1] or 0) > 0}


def _q(value: str) -> str:
    return "'" + str(value).replace("\\", "\\\\").replace("'", "\\'") + "'"


def _lit(value) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return "0"
        return repr(value)
    text = str(value).replace("\\", "\\\\").replace("'", "\\'")
    return "'" + text + "'"


def _insert(table: str, columns: list[str], rows: list[tuple], step: Step, label: str) -> int:
    if not rows:
        return 0
    col_sql = ", ".join(columns)
    wrote = 0
    batch = 400
    for i in range(0, len(rows), batch):
        chunk = rows[i:i + batch]
        values = ",".join("(" + ",".join(_lit(v) for v in row) + ")" for row in chunk)
        CH.command(f"INSERT INTO {table} ({col_sql}) VALUES {values}")
        wrote += len(chunk)
        step.progress = min(95, 20 + int(75 * wrote / len(rows)))
        step.note = f"{label}已写入 {wrote} 行"
    return wrote


def _mysql():
    url = urlparse(os.environ["MYSQL_URL"])
    return pymysql.connect(
        host=url.hostname or "mysql",
        port=url.port or 3306,
        user=unquote(url.username or "regime"),
        password=unquote(url.password or ""),
        database=(url.path or "/regime").lstrip("/") or "regime",
        charset="utf8mb4",
        autocommit=False,
    )


def _cell(text: str):
    raw = (text or "").strip()
    if raw in {"", "\\N", "NULL", "null"}:
        return None
    return raw


def step_stock(step: Step) -> None:
    bars = _scalar("SELECT count() FROM ods.market_bar")
    daily = _scalar("SELECT count() FROM dwd.bar_daily")
    symbols = _scalar("SELECT uniqExact(symbol) FROM dwd.bar_daily")
    span = CH.query(
        "SELECT toString(min(trade_date)), toString(max(trade_date)) "
        "FROM dwd.bar_daily WHERE asset_type = 'EQUITY'"
    ).result_rows
    lo, hi = (span[0] if span else ("", ""))
    step.note = (
        f"行情表 {bars} 行，标准日频 {daily} 行，标的 {symbols} 个，"
        f"个股区间 {lo or '—'} 至 {hi or '—'}。不重新导入，这些行保持原样。"
    )
    step.state = "skipped" if bars else "done"
    step.progress = 100


def step_index(step: Step) -> None:
    root = _root_or_raise()
    panel = _read_panel(root / "raw" / "model" / "index_panel.tsv")
    ohlc = _read_index_csv(root / "raw" / "quotes", set(panel) | _INDEX_CODES)
    symbols = sorted(set(panel) | {s for s, _d in ohlc})
    symbols = [s for s in symbols if s in _INDEX_CODES or s in panel]
    if not symbols:
        raise RuntimeError("本地指数文件里没有沪深300等代码")
    have_dwd = _present("dwd.bar_daily", symbols)
    have_ods = _present("ods.market_bar", symbols)
    missing = [s for s in symbols if s not in have_dwd or s not in have_ods]
    if not missing:
        step.state = "skipped"
        step.progress = 100
        step.note = f"指数 {len(symbols)} 个已在行情表中，未覆盖。"
        return
    ods_rows, dwd_rows = [], []
    for symbol in missing:
        dates = set(panel.get(symbol, {}))
        dates.update(d for (s, d) in ohlc if s == symbol)
        for day in sorted(dates):
            bar = ohlc.get((symbol, day))
            close = panel.get(symbol, {}).get(day)
            if bar is not None:
                open_, high, low, close, volume, amount = bar
            elif close is not None:
                open_ = high = low = close
                volume = amount = 0.0
            else:
                continue
            if min(open_, high, low, close) <= 0:
                continue
            avail = f"{day} 15:00:00"
            if symbol not in have_ods:
                ods_rows.append((
                    symbol, day, open_, high, low, close, volume, avail,
                    "LOCAL_INDEX", "PUBLIC", 0, f"LOCAL_INDEX:{symbol}:{day}",
                    amount, 1, "INDEX",
                ))
            if symbol not in have_dwd:
                dwd_rows.append((
                    symbol, day, "INDEX", open_, high, low, close, volume, amount,
                    avail, "LOCAL_INDEX", "PUBLIC", 0, f"LOCAL_INDEX:{symbol}:{day}",
                    1, "PRICE",
                ))
    _insert("ods.market_bar", _ODS_COLS, ods_rows, step, "贴源指数")
    _insert("dwd.bar_daily", _DWD_COLS, dwd_rows, step, "标准指数")
    names = "、".join(missing)
    step.note = (
        f"新补指数 {names}。贴源 {len(ods_rows)} 行，标准日频 {len(dwd_rows)} 行。"
        f"已在库的指数未改。"
    )
    step.progress = 100


def step_cross(step: Step) -> None:
    root = _root_or_raise()
    path = root / "raw" / "crossasset" / "crossasset_daily.csv"
    if not path.is_file():
        raise RuntimeError(f"找不到 {path.name}")
    grouped: dict[str, list[tuple]] = {}
    names: dict[str, str] = {}
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for rec in csv.DictReader(handle):
            code = (rec.get("indicator_code") or "").strip()
            if not code.isdigit():
                continue
            symbol = f"JY:{code}"
            day = (rec.get("trade_date") or "").strip()
            try:
                value = float(rec.get("value") or "")
            except ValueError:
                continue
            if value <= 0 or len(day) < 10:
                continue
            kind = (rec.get("asset_class") or "").strip().upper()
            if kind not in _ASSET_OK:
                kind = "COMMODITY"
            value_kind = "YIELD" if kind == "BOND" else "LEVEL"
            names[symbol] = (rec.get("indicator_name") or symbol).strip()
            bucket = grouped.setdefault(symbol, {})
            bucket[day[:10]] = (day[:10], value, kind, value_kind)
    if not grouped:
        raise RuntimeError("跨资产文件没有可写入的行")
    have_dwd = _present("dwd.bar_daily", list(grouped))
    have_ods = _present("ods.market_bar", list(grouped))
    missing = [s for s in grouped if s not in have_dwd or s not in have_ods]
    if not missing:
        step.state = "skipped"
        step.progress = 100
        step.note = f"跨资产 {len(grouped)} 条序列已在库中，未覆盖。"
        return
    ods_rows, dwd_rows = [], []
    for symbol in missing:
        for day, value, kind, value_kind in grouped[symbol].values():
            avail = f"{day} 15:00:00"
            if symbol not in have_ods:
                ods_rows.append((
                    symbol, day, value, value, value, value, 0, avail,
                    "LOCAL_CROSSASSET", "PUBLIC", 0, f"LOCAL_CROSSASSET:{symbol}:{day}",
                    0, 1, kind,
                ))
            if symbol not in have_dwd:
                dwd_rows.append((
                    symbol, day, kind, value, value, value, value, 0, 0,
                    avail, "LOCAL_CROSSASSET", "PUBLIC", 0, f"LOCAL_CROSSASSET:{symbol}:{day}",
                    1, value_kind,
                ))
    _insert("ods.market_bar", _ODS_COLS, ods_rows, step, "贴源跨资产")
    _insert("dwd.bar_daily", _DWD_COLS, dwd_rows, step, "标准跨资产")
    label = "、".join(f"{s} {names.get(s, '')}" for s in missing)
    step.note = f"新补 {label}。已在库的序列未改。债券收盘列是收益率，商品和汇率是水平值。"
    step.progress = 100


def step_macro(step: Step) -> None:
    ch_n = _scalar("SELECT count() FROM ods.macro_indicator")
    dwd_n = _scalar("SELECT count() FROM dwd.macro_indicator")
    my_n = _mysql_scalar("SELECT COUNT(*) FROM ods_macro_indicator")
    if ch_n and dwd_n and my_n:
        hit = _macro_hits()
        step.state = "skipped"
        step.progress = 100
        step.note = f"宏观已有 {ch_n} 行，未重灌。页面关注的指标在库情况：{hit}"
        return
    rows = _read_macro(_root_or_raise() / "stage" / "my_macro.tsv")
    if not rows:
        raise RuntimeError("宏观文件没有可写入的行")
    step.progress = 25
    if ch_n == 0:
        _insert("ods.macro_indicator", _MACRO_COLS, [r[:11] for r in rows], step, "宏观时序")
    if dwd_n == 0:
        dwd_rows = [(r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9], r[10]) for r in rows]
        _insert("dwd.macro_indicator", _MACRO_DWD_COLS, dwd_rows, step, "宏观标准层")
    if my_n == 0:
        _mysql_macro(rows)
    hit = _macro_hits()
    step.note = f"补入宏观 {len(rows)} 行。原先已有的表未清空。页面关注的指标：{hit}"
    step.progress = 100


def step_news(step: Step) -> None:
    before = _mysql_scalar("SELECT COUNT(*) FROM ods_news")
    path = _root_or_raise() / "stage" / "my_news.tsv"
    if not path.is_file():
        raise RuntimeError(f"找不到 {path.name}")
    payload = []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for rec in csv.DictReader(handle, delimiter="\t"):
            doc_id = _cell(rec.get("doc_id") or "")
            title = _cell(rec.get("title") or "")
            published = _cell(rec.get("publish_time") or "")
            if not doc_id or not title or not published:
                continue
            channel = _cell(rec.get("channel") or "") or "news"
            if channel not in _CHANNEL_OK:
                channel = "news"
            data_class = _cell(rec.get("data_class") or "") or "PUBLIC"
            if data_class not in _CLASS_OK:
                data_class = "PUBLIC"
            payload.append((
                doc_id[:64], title[:512], _cell(rec.get("summary") or ""),
                published, _cell(rec.get("available_at") or "") or published,
                (_cell(rec.get("source_name") or "") or "")[:64],
                channel, (_cell(rec.get("category") or "") or "")[:32],
                _cell(rec.get("entities") or ""),
                (_cell(rec.get("url") or "") or "")[:1024],
                (_cell(rec.get("content_ref") or "") or "")[:255],
                data_class,
            ))
    if not payload:
        raise RuntimeError("资讯文件没有可写入的行")
    conn = _mysql()
    try:
        with conn.cursor() as cur:
            for i in range(0, len(payload), 200):
                cur.executemany(
                    "INSERT IGNORE INTO ods_news "
                    "(doc_id, title, summary, publish_time, available_at, source_name, "
                    "channel, category, entities, url, content_ref, data_class) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    payload[i:i + 200],
                )
                step.progress = min(95, int(100 * (i + len(payload[i:i + 200])) / len(payload)))
        conn.commit()
    finally:
        conn.close()
    after = _mysql_scalar("SELECT COUNT(*) FROM ods_news")
    added = after - before
    step.progress = 100
    if added <= 0:
        step.state = "skipped"
        step.note = f"资讯已有 {before} 篇，本地文件没有新的文档编号。"
        return
    step.note = f"在原有 {before} 篇上新增 {added} 篇。已有文档编号未覆盖。"


def step_breadth(step: Step) -> None:
    have = _scalar("SELECT count() FROM ods.market_breadth")
    if have:
        step.state = "skipped"
        step.progress = 100
        step.note = f"市场宽度已有 {have} 行，未重算。"
        return
    step.note = "按最近交易日成交额最大的 200 只已入库个股汇总涨跌家数和均线占比"
    step.progress = 30
    CH.command(_BREADTH_SQL)
    got = _scalar("SELECT count() FROM ods.market_breadth")
    if got <= 0:
        raise RuntimeError("宽度汇总没有写出行")
    step.note = (
        f"写入宽度 {got} 个交易日。样本是最近交易日成交额最大的 200 只个股，"
        f"涨跌用前收比较，均线用 20 日和 60 日收盘均线。其余行情行未改。"
    )
    step.progress = 100


_ODS_COLS = [
    "symbol", "trade_date", "open", "high", "low", "close", "volume", "available_at",
    "source", "data_class", "quality_flags", "lineage_key", "amount", "is_real", "asset_type",
]
_DWD_COLS = [
    "symbol", "trade_date", "asset_type", "open", "high", "low", "close", "volume", "amount",
    "available_at", "source", "data_class", "quality_flags", "lineage_key", "is_real", "value_kind",
]
_MACRO_COLS = [
    "indicator_code", "indicator_name", "frequency", "unit", "period_end", "release_date",
    "release_date_source", "value", "available_at", "stat_source", "data_class",
]
_MACRO_DWD_COLS = _MACRO_COLS[:]

_BREADTH_SQL = """
INSERT INTO ods.market_breadth
(trade_date, n_equities, n_advancers, n_decliners, n_unchanged, n_limit_up, n_limit_down,
 pct_above_ma20, pct_above_ma60, median_ret_1d, mean_ret_1d, cross_sec_vol, amount_total, available_at)
WITH picked AS (
    SELECT symbol FROM (
        SELECT symbol, argMax(amount, ingested_at) AS amt
        FROM ods.market_bar
        WHERE asset_type = 'EQUITY' AND is_real = 1
          AND trade_date = (
              SELECT max(trade_date) FROM ods.market_bar
              WHERE asset_type = 'EQUITY' AND is_real = 1
          )
        GROUP BY symbol
        ORDER BY amt DESC
        LIMIT 200
    )
),
bars AS (
    SELECT symbol, trade_date,
           argMax(close, ingested_at) AS close,
           argMax(amount, ingested_at) AS amount
    FROM ods.market_bar
    WHERE asset_type = 'EQUITY' AND is_real = 1
      AND symbol IN (SELECT symbol FROM picked)
    GROUP BY symbol, trade_date
),
win AS (
    SELECT symbol, trade_date, close, amount,
           lagInFrame(close, 1, 0) OVER (
               PARTITION BY symbol ORDER BY trade_date
               ROWS BETWEEN 1 PRECEDING AND CURRENT ROW
           ) AS prev_close,
           avg(close) OVER (
               PARTITION BY symbol ORDER BY trade_date
               ROWS BETWEEN 19 PRECEDING AND CURRENT ROW
           ) AS ma20,
           count() OVER (
               PARTITION BY symbol ORDER BY trade_date
               ROWS BETWEEN 19 PRECEDING AND CURRENT ROW
           ) AS n20,
           avg(close) OVER (
               PARTITION BY symbol ORDER BY trade_date
               ROWS BETWEEN 59 PRECEDING AND CURRENT ROW
           ) AS ma60,
           count() OVER (
               PARTITION BY symbol ORDER BY trade_date
               ROWS BETWEEN 59 PRECEDING AND CURRENT ROW
           ) AS n60
    FROM bars
)
SELECT
    trade_date,
    toUInt16(count()),
    toUInt16(countIf(close > prev_close)),
    toUInt16(countIf(close < prev_close)),
    toUInt16(countIf(close = prev_close)),
    toUInt16(countIf(close / prev_close - 1 >= 0.098)),
    toUInt16(countIf(close / prev_close - 1 <= -0.098)),
    toFloat32(countIf(n20 >= 20 AND close >= ma20) * 100.0 / greatest(countIf(n20 >= 20), 1)),
    toFloat32(countIf(n60 >= 60 AND close >= ma60) * 100.0 / greatest(countIf(n60 >= 60), 1)),
    toFloat32(quantileExact(0.5)((close / prev_close - 1) * 100)),
    toFloat32(avg((close / prev_close - 1) * 100)),
    toFloat32(stddevPop((close / prev_close - 1) * 100)),
    sum(amount),
    toDateTime64(concat(toString(trade_date), ' 15:00:00'), 3, 'Asia/Shanghai')
FROM win
WHERE prev_close > 0
GROUP BY trade_date
SETTINGS max_memory_usage = 400000000
"""


def _read_panel(path: Path) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    if not path.is_file():
        return out
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for rec in csv.DictReader(handle, delimiter="\t"):
            symbol = (rec.get("symbol") or "").strip()
            day = (rec.get("trade_date") or "").strip()[:10]
            if symbol not in _INDEX_CODES or len(day) < 10:
                continue
            try:
                close = float(rec.get("close") or "")
            except ValueError:
                continue
            if close > 0:
                out.setdefault(symbol, {})[day] = close
    return out


def _read_index_csv(folder: Path, wanted: set[str]) -> dict[tuple[str, str], tuple]:
    out: dict[tuple[str, str], tuple] = {}
    if not folder.is_dir():
        return out
    for path in sorted(folder.glob("*index*.csv")):
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle)
            header = next(reader, None)
            if not header:
                continue
            for rec in reader:
                if len(rec) < 8:
                    continue
                symbol = rec[1].strip()
                if symbol not in wanted:
                    continue
                day = rec[2].strip()[:10]
                try:
                    open_, high, low, close = (float(rec[3]), float(rec[4]), float(rec[5]), float(rec[6]))
                    volume = float(rec[10]) if len(rec) > 10 and rec[10] else 0.0
                    amount = float(rec[11]) if len(rec) > 11 and rec[11] else 0.0
                except ValueError:
                    continue
                if min(open_, high, low, close) <= 0:
                    continue
                out[(symbol, day)] = (open_, high, low, close, volume, amount)
    return out


def _read_macro(path: Path) -> list[tuple]:
    if not path.is_file():
        raise RuntimeError(f"找不到 {path.name}")
    rows = []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for rec in csv.DictReader(handle, delimiter="\t"):
            code = _cell(rec.get("indicator_code") or "")
            name = _cell(rec.get("indicator_name") or "")
            period = _cell(rec.get("period_end") or "")
            release = _cell(rec.get("release_date") or "")
            if not code or not name or not period or not release:
                continue
            try:
                value = float(_cell(rec.get("value") or "") or "")
            except (TypeError, ValueError):
                continue
            freq = (_cell(rec.get("frequency") or "") or "M").upper()
            if freq not in _FREQ_OK:
                freq = "M"
            origin = _cell(rec.get("release_date_source") or "") or "unknown"
            if origin not in _REL_OK:
                origin = "unknown"
            data_class = _cell(rec.get("data_class") or "") or "PUBLIC"
            if data_class not in _CLASS_OK:
                data_class = "PUBLIC"
            available = _cell(rec.get("available_at") or "") or f"{release} 09:30:00"
            yoy = _num(_cell(rec.get("yoy") or ""))
            mom = _num(_cell(rec.get("mom") or ""))
            unit = (_cell(rec.get("unit") or "") or "")[:32]
            source = (_cell(rec.get("stat_source") or "") or "")[:64]
            rows.append((
                code[:64], name[:128], freq, unit, period[:10], release[:10], origin,
                value, available, source, data_class, yoy, mom,
            ))
    return rows


def _num(text):
    if text is None:
        return None
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _macro_hits() -> str:
    lit = ",".join(_q(c) for c in _MACRO_WATCH)
    rows = CH.query(
        "SELECT indicator_code, count() FROM ods.macro_indicator "
        f"WHERE indicator_code IN ({lit}) GROUP BY indicator_code"
    ).result_rows
    found = {str(r[0]): int(r[1]) for r in rows}
    return "，".join(f"{c} {found.get(c, 0)} 期" for c in _MACRO_WATCH)


def _mysql_scalar(sql: str) -> int:
    conn = _mysql()
    try:
        with conn.cursor() as cur:
            cur.execute(sql)
            row = cur.fetchone()
        return int(row[0] or 0) if row else 0
    finally:
        conn.close()


def _mysql_macro(rows: list[tuple]) -> None:
    conn = _mysql()
    try:
        with conn.cursor() as cur:
            for i in range(0, len(rows), 300):
                chunk = rows[i:i + 300]
                cur.executemany(
                    "INSERT IGNORE INTO ods_macro_indicator "
                    "(indicator_code, indicator_name, frequency, unit, period_end, release_date, "
                    "release_date_source, value, available_at, stat_source, data_class, yoy, mom) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    [
                        (r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9], r[10], r[11], r[12])
                        for r in chunk
                    ],
                )
        conn.commit()
    finally:
        conn.close()


_PLAN = [
    (
        "stock",
        "核对已有行情",
        "统计当前库里的日线范围和行数。quotation.sqlite 已经进库的部分不会重导，也不会删除。",
        step_stock,
    ),
    (
        "index",
        "补指数",
        "从本地指数收盘和日线文件补沪深300等指数。某个代码只要标准日频里已经有行，就整段跳过。",
        step_index,
    ),
    (
        "cross",
        "补汇率、债券和商品",
        "把本地汇率、国债收益率、伦敦金、布伦特和铜写入行情表，代码使用页面读取的 JY: 前缀。已有代码不覆盖。",
        step_cross,
    ),
    (
        "macro",
        "补宏观",
        "把本地 PMI、CPI、M2、SHIBOR、PPI 等序列写入宏观表。三张宏观表都已有行时不重灌。",
        step_macro,
    ),
    (
        "news",
        "补资讯",
        "把本地新闻写入资讯表。已有文档按文档编号保留，不覆盖。",
        step_news,
    ),
    (
        "breadth",
        "汇总市场宽度",
        "只在宽度表为空时，用已入库个股里成交额最大的 200 只计算涨跌家数和站上均线的比例。不改行情行。",
        step_breadth,
    ),
]
