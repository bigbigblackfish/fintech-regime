#!/usr/bin/env python3
"""生成任务一、任务二日报。由 DAILY_REPORT 流水线在每晚 21:00 调用。"""
from __future__ import annotations

import base64
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "packages"))
sys.path.insert(0, str(HERE))

from core.daily_report import render_markdown, task1_report, task2_report  # noqa: E402
from core.models.drive import DRIVES, build_drive  # noqa: E402
from core.trade_date import display_trade_date  # noqa: E402

QSET = "SETTINGS max_memory_usage=250000000, max_threads=1"
SH = ZoneInfo("Asia/Shanghai")


def _env() -> dict:
    out = {}
    path = ROOT / ".env"
    if not path.is_file():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            out[key.strip()] = value.strip().strip('"').strip("'")
    return out


ENV = _env()


def _mysql():
    import pymysql
    import pymysql.cursors
    from urllib.parse import unquote, urlparse
    url = os.environ.get("MYSQL_URL", "").strip()
    if not url:
        user = ENV.get("MYSQL_USER", "regime")
        password = ENV.get("MYSQL_PASSWORD", "")
        url = f"mysql://{user}:{password}@127.0.0.1:3306/regime"
    parsed = urlparse(url)
    return pymysql.connect(
        host=parsed.hostname or "mysql",
        port=parsed.port or 3306,
        user=unquote(parsed.username or "regime"),
        password=unquote(parsed.password or ""),
        database=(parsed.path or "/regime").lstrip("/") or "regime",
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        autocommit=True,
        connect_timeout=5,
    )


def _ch_url() -> str:
    url = os.environ.get("CH_HTTP", "").strip() or "http://127.0.0.1:8123/"
    return url if url.endswith("/") else url + "/"


def ch(sql: str) -> str:
    req = urllib.request.Request(_ch_url(), data=sql.encode("utf-8"), method="POST")
    user = os.environ.get("CH_USER") or ENV.get("CH_USER", "")
    password = os.environ.get("CH_PASSWORD") or ENV.get("CH_PASSWORD", "")
    token = f"{user}:{password}".encode("utf-8")
    req.add_header("Authorization", "Basic " + base64.b64encode(token).decode("ascii"))
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            body = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise RuntimeError(detail[:800]) from exc
    if body.startswith("Code:"):
        raise RuntimeError(body[:800])
    return body


def _day_query(sql: str) -> str:
    text = ch(sql).strip()
    if not text or text == "\\N" or text.startswith("1970-"):
        return ""
    return text[:10]


def _asof():
    today = datetime.now(SH).date()
    latest = None
    try:
        conn = _mysql()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT MAX(cal_date) AS d FROM dim_calendar "
                    "WHERE is_trading_day=1 AND cal_date<=%s",
                    (today.isoformat(),),
                )
                row = cur.fetchone() or {}
            value = row.get("d")
            if hasattr(value, "isoformat"):
                latest = value if not isinstance(value, str) else None
                if isinstance(value, str):
                    from datetime import date
                    latest = date.fromisoformat(value[:10])
            elif value:
                from datetime import date
                latest = date.fromisoformat(str(value)[:10])
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        print(f"交易日历不可用，参照日按周末回退: {exc}")
    return display_trade_date(today, latest)


def _watermarks() -> list[dict]:
    conn = _mysql()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT dataset, target, last_period_end, last_run_at, status, note "
                "FROM ingestion_watermark ORDER BY dataset, target"
            )
            rows = cur.fetchall()
    finally:
        conn.close()
    return list(rows)


def _coverage(asof):
    """上市交易标的的收盘覆盖。同一只股票取各来源中的最新日，不按来源分列。"""
    from core.base_catalog import coverage_count_sql, coverage_ends_sql

    found: dict[str, dict] = {}
    for line in ch(coverage_count_sql(asof, tsv=True)).splitlines():
        if not line.strip():
            continue
        asset, symbols, current, inactive, latest = (line.split("\t") + ["", "", "", "", ""])[:5]
        if latest in {"\\N", "None"} or latest.startswith("1970"):
            latest = ""
        found[asset] = {
            "asset_type": asset,
            "total": int(float(symbols or 0)),
            "current": int(float(current or 0)),
            "inactive": int(float(inactive or 0)),
            "latest": latest[:10],
            "ends": [],
        }
    ends_sql = coverage_ends_sql(closed=asof)
    if "FORMAT" not in ends_sql:
        ends_sql += " FORMAT TabSeparated"
    for line in ch(ends_sql).splitlines():
        if not line.strip():
            continue
        asset, day, count = (line.split("\t") + ["", "", "0"])[:3]
        if asset not in found or not day or day.startswith("1970"):
            continue
        found[asset]["ends"].append((day[:10], int(float(count or 0))))
    return [found[key] for key in ("EQUITY", "INDEX") if key in found]


def _spans() -> list[dict]:
    text = ch(
        "SELECT asset_type, source, toString(max(latest)), count() FROM dws.bar_symbol_span "
        f"GROUP BY asset_type, source {QSET} FORMAT TSV"
    )
    spans = []
    for line in text.splitlines():
        if not line.strip():
            continue
        asset, source, latest, symbols = (line.split("\t") + ["", "", "", "0"])[:4]
        spans.append({
            "asset_type": asset,
            "source": source,
            "latest": latest[:10],
            "symbols": int(symbols or 0),
        })
    return spans


def _tsv(sql: str) -> list[list[str]]:
    text = ch(sql if "FORMAT TSV" in sql else sql + " FORMAT TSV")
    return [line.split("\t") for line in text.splitlines() if line.strip()]


def _symbols(kind: str, key: str) -> list[str]:
    found = []
    for spec in DRIVES.values():
        for item in spec["inputs"]:
            if item["kind"] == kind and item.get(key):
                found.append(item[key])
    return sorted(set(found))


def _sql_in(values: list[str]) -> str:
    return ",".join("'" + item.replace("'", "") + "'" for item in values)


def _watermark_facts(rows: list[dict]) -> dict:
    chosen: dict[str, dict] = {}
    for row in rows:
        dataset = str(row.get("dataset") or "")
        period = row.get("last_period_end")
        period_text = period.isoformat()[:10] if hasattr(period, "isoformat") else str(period or "")[:10]
        run_at = row.get("last_run_at")
        run_text = run_at.strftime("%Y-%m-%d %H:%M:%S") if hasattr(run_at, "strftime") else str(run_at or "")[:19]
        status = str(row.get("status") or "")
        current = chosen.get(dataset)
        if status == "EMPTY_BY_DESIGN" and current and current.get("status") != "EMPTY_BY_DESIGN":
            continue
        if current and current.get("last_period_end") and period_text and period_text < current["last_period_end"]:
            continue
        chosen[dataset] = {"status": status, "last_period_end": period_text, "last_run_at": run_text}
    return chosen


def _model_facts(watermark_rows: list[dict]) -> dict:
    facts = {
        "bars": {}, "macro": {}, "breadth": {}, "features": {},
        "hmm": {}, "verdict": {}, "pelt": {}, "factor": {},
        "watermarks": _watermark_facts(watermark_rows),
    }
    symbols = _symbols("bar", "symbol")
    if symbols:
        for symbol, latest in _tsv(
            "SELECT symbol, toString(max(latest)) FROM dws.bar_symbol_span "
            f"WHERE symbol IN ({_sql_in(symbols)}) GROUP BY symbol {QSET}"
        ):
            facts["bars"][symbol] = {"as_of": latest[:10], "updated_at": ""}
    codes = _symbols("macro", "code")
    if codes:
        for code, period_end, ingested_at in _tsv(
            "SELECT indicator_code, toString(max(period_end)), toString(max(ingested_at)) "
            "FROM ods.macro_indicator "
            f"WHERE indicator_code IN ({_sql_in(codes)}) GROUP BY indicator_code {QSET}"
        ):
            facts["macro"][code] = {"as_of": period_end[:10], "updated_at": ingested_at[:19]}
    breadth = _tsv(
        "SELECT toString(max(trade_date)), toString(max(computed_at)) FROM ods.market_breadth " + QSET
    )
    if breadth and breadth[0][0]:
        facts["breadth"] = {"as_of": breadth[0][0][:10], "updated_at": (breadth[0][1] if len(breadth[0]) > 1 else "")[:19]}
    features = _tsv(
        "SELECT toString(max(trade_date)), toString(max(computed_at)) FROM dws.daily_features "
        "WHERE feature_version = 'real-feat-v1' " + QSET
    )
    if features and features[0][0]:
        facts["features"] = {"as_of": features[0][0][:10], "updated_at": (features[0][1] if len(features[0]) > 1 else "")[:19]}
    for version, day, computed_at in _tsv(
        "SELECT model_version, toString(max(trade_date)), toString(max(computed_at)) FROM ads.regime_hmm "
        "WHERE model_version IN ('hmm-gauss-diag-v2', 'hmm-cross-diag-v1') "
        f"GROUP BY model_version {QSET}"
    ):
        facts["hmm"][version] = {"as_of": day[:10], "computed_at": computed_at[:19]}
    for version, day, computed_at in _tsv(
        "SELECT model_version, toString(max(trade_date)), toString(max(computed_at)) "
        f"FROM ads.regime_verdict GROUP BY model_version {QSET}"
    ):
        facts["verdict"][version] = {"as_of": day[:10], "computed_at": computed_at[:19]}
    pelt = _tsv(
        "SELECT toString(max(end_date)), toString(max(computed_at)) FROM ads.changepoint_segment "
        "WHERE model_version = 'pelt-l2-v1' AND series = 'mkt_ret_1d' " + QSET
    )
    if pelt and pelt[0][0]:
        facts["pelt"] = {"as_of": pelt[0][0][:10], "computed_at": (pelt[0][1] if len(pelt[0]) > 1 else "")[:19]}
    factor = _tsv(
        "SELECT toString(max(trade_date)), toString(max(computed_at)) FROM dws.stock_factor_score "
        "WHERE model_version = 'xs-factor-v1' AND method = 'equal_weight' " + QSET
    )
    if factor and factor[0][0]:
        facts["factor"] = {"as_of": factor[0][0][:10], "computed_at": (factor[0][1] if len(factor[0]) > 1 else "")[:19]}
    return facts


def _model_rows(schedules: list[dict], watermark_rows: list[dict]) -> list[dict]:
    facts = _model_facts(watermark_rows)
    rows = []
    for model_id in DRIVES:
        drive = build_drive(model_id, facts, schedules)
        drive["model_id"] = model_id
        rows.append(drive)
    return rows


def _schedules() -> list[dict]:
    conn = _mysql()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT schedule_id, dataset, freq, run_at, enabled, note FROM ingestion_schedule"
            )
            return list(cur.fetchall())
    finally:
        conn.close()


def _titles() -> dict[str, str]:
    try:
        from core.models.registry import BY_ID
    except Exception:  # noqa: BLE001
        return {}
    return {key: row for key, row in BY_ID.items()}


def main() -> int:
    asof = _asof()
    generated = datetime.now(SH).strftime("%Y-%m-%d %H:%M:%S")
    feature_day = _day_query(
        "SELECT toString(max(trade_date)) FROM dws.daily_features "
        f"WHERE feature_version = 'real-feat-v1' {QSET}"
    )
    marks = _watermarks()
    spans = _spans()
    coverage = _coverage(asof)
    equity = next(
        (str(row.get("latest") or "") for row in coverage if row.get("asset_type") == "EQUITY"),
        "",
    )
    task1 = task1_report(
        marks, spans, asof=asof, feature_day=feature_day, generated_at=generated, coverage=coverage,
    )
    schedules = _schedules()
    titles = _titles()
    models = _model_rows(schedules, marks)
    for row in models:
        spec = titles.get(row["model_id"]) or {}
        row["title"] = str(spec.get("title") or row["model_id"])
        row["asset_class"] = str(spec.get("asset_class") or "")
    task2 = task2_report(
        models, asof=asof, feature_day=feature_day, equity_day=equity or "", generated_at=generated,
    )
    out = HERE / "raw" / "reports" / asof.isoformat()
    out.mkdir(parents=True, exist_ok=True)
    task1_path = out / "task1-data.md"
    task2_path = out / "task2-model.md"
    task1_path.write_text(render_markdown(task1), encoding="utf-8")
    task2_path.write_text(render_markdown(task2), encoding="utf-8")
    alerts = [item for item in task1["alerts"] + task2["alerts"] if item.startswith("异常") or item.startswith("缺口")]
    print(f"任务一 {task1_path}")
    print(f"任务二 {task2_path}")
    print(f"重点 {len(alerts)} 条")
    try:
        from core.run_log import emit
        emit(
            "ingestion",
            "ERROR" if any(item.startswith("异常") for item in alerts) else "INFO",
            "report",
            f"日报已写入 {asof.isoformat()}，重点 {len(alerts)} 条。任务一 {task1_path.name}，任务二 {task2_path.name}。",
            trace_id=f"daily-report-{asof.isoformat()}",
            source="daily-report",
            pipeline="DAILY_REPORT",
            schedule_id="sch_daily_report",
            status="SUCCEEDED",
            write_minio=False,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"运行日志未写入: {exc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
