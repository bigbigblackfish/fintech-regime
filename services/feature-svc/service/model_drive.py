"""给模型目录补上计算时间、数据截止日和调度。查询都带内存上限，不扫行情明细。"""
from __future__ import annotations

import logging

from core.models.drive import DRIVES, build_drive

LOG = logging.getLogger("feature-svc")
_LIMIT = "SETTINGS max_memory_usage=250000000, max_threads=1"


def _sql_in(values: list[str]) -> str:
    return ",".join("'" + item.replace("'", "") + "'" for item in values)


def _collect(spec_kind: str, key: str) -> list[str]:
    found = []
    for spec in DRIVES.values():
        for item in spec["inputs"]:
            if item["kind"] == spec_kind and item.get(key):
                found.append(item[key])
    return sorted(set(found))


def _safe(query, sql: str):
    try:
        return query(sql)
    except Exception as exc:  # noqa: BLE001
        LOG.warning("模型驱动查询失败: %s", exc)
        return []


def _pair(rows) -> dict:
    out = {}
    for row in rows or []:
        if len(row) < 3:
            continue
        out[str(row[0])] = {"as_of": str(row[1])[:10], "computed_at": str(row[2])[:19]}
    return out


def load_facts(query) -> dict:
    facts = {
        "bars": {},
        "macro": {},
        "breadth": {},
        "features": {},
        "hmm": {},
        "verdict": {},
        "pelt": {},
        "factor": {},
        "watermarks": {},
    }
    symbols = _collect("bar", "symbol")
    if symbols:
        for symbol, latest in _safe(
            query,
            "SELECT symbol, toString(max(latest)) FROM dws.bar_symbol_span "
            f"WHERE symbol IN ({_sql_in(symbols)}) GROUP BY symbol {_LIMIT}",
        ):
            facts["bars"][str(symbol)] = {"as_of": str(latest)[:10], "updated_at": ""}
    codes = _collect("macro", "code")
    if codes:
        for code, period_end, ingested_at in _safe(
            query,
            "SELECT indicator_code, toString(max(period_end)), toString(max(ingested_at)) "
            "FROM ods.macro_indicator "
            f"WHERE indicator_code IN ({_sql_in(codes)}) GROUP BY indicator_code {_LIMIT}",
        ):
            facts["macro"][str(code)] = {"as_of": str(period_end)[:10], "updated_at": str(ingested_at)[:19]}
    breadth = _safe(
        query,
        "SELECT toString(max(trade_date)), toString(max(computed_at)) FROM ods.market_breadth " + _LIMIT,
    )
    if breadth and breadth[0][0]:
        facts["breadth"] = {"as_of": str(breadth[0][0])[:10], "updated_at": str(breadth[0][1] or "")[:19]}
    features = _safe(
        query,
        "SELECT toString(max(trade_date)), toString(max(computed_at)) FROM dws.daily_features "
        "WHERE feature_version = 'real-feat-v1' " + _LIMIT,
    )
    if features and features[0][0]:
        facts["features"] = {"as_of": str(features[0][0])[:10], "updated_at": str(features[0][1] or "")[:19]}
    facts["hmm"] = _pair(_safe(
        query,
        "SELECT model_version, toString(max(trade_date)), toString(max(computed_at)) "
        "FROM ads.regime_hmm "
        "WHERE model_version IN ('hmm-gauss-diag-v2', 'hmm-cross-diag-v1') "
        f"GROUP BY model_version {_LIMIT}",
    ))
    facts["verdict"] = _pair(_safe(
        query,
        "SELECT model_version, toString(max(trade_date)), toString(max(computed_at)) "
        f"FROM ads.regime_verdict GROUP BY model_version {_LIMIT}",
    ))
    pelt = _safe(
        query,
        "SELECT toString(max(end_date)), toString(max(computed_at)) FROM ads.changepoint_segment "
        "WHERE model_version = 'pelt-l2-v1' AND series = 'mkt_ret_1d' " + _LIMIT,
    )
    if pelt and pelt[0][0]:
        facts["pelt"] = {"as_of": str(pelt[0][0])[:10], "computed_at": str(pelt[0][1] or "")[:19]}
    factor = _safe(
        query,
        "SELECT toString(max(trade_date)), toString(max(computed_at)) FROM dws.stock_factor_score "
        "WHERE model_version = 'xs-factor-v1' " + _LIMIT,
    )
    if factor and factor[0][0]:
        facts["factor"] = {"as_of": str(factor[0][0])[:10], "computed_at": str(factor[0][1] or "")[:19]}
    facts["watermarks"] = _watermarks()
    return facts


def _watermarks() -> dict:
    try:
        from service.model_runtime import _connect
        conn = _connect()
    except Exception as exc:  # noqa: BLE001
        LOG.warning("模型驱动读不到水位: %s", exc)
        return {}
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT dataset, target, last_period_end, last_run_at, status FROM ingestion_watermark"
            )
            rows = cur.fetchall()
    except Exception as exc:  # noqa: BLE001
        LOG.warning("水位表不可用: %s", exc)
        return {}
    finally:
        conn.close()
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


def load_schedules() -> list[dict]:
    try:
        from service.model_runtime import _connect
        conn = _connect()
    except Exception as exc:  # noqa: BLE001
        LOG.warning("模型驱动读不到调度: %s", exc)
        return []
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT schedule_id, dataset, freq, run_at, enabled, note FROM ingestion_schedule"
            )
            rows = cur.fetchall()
    except Exception as exc:  # noqa: BLE001
        LOG.warning("调度表不可用: %s", exc)
        return []
    finally:
        conn.close()
    return [
        {
            "schedule_id": row.get("schedule_id"),
            "dataset": row.get("dataset"),
            "freq": row.get("freq"),
            "run_at": row.get("run_at"),
            "enabled": int(row.get("enabled") or 0),
            "note": row.get("note") or "",
        }
        for row in rows
    ]


def attach_drives(rows: list[dict], query) -> None:
    facts = load_facts(query)
    schedules = load_schedules()
    for row in rows:
        row["drive"] = build_drive(row.get("model_id") or "", facts, schedules)
