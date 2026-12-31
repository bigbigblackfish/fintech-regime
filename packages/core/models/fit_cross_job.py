"""把联合模型结果写入 ClickHouse，并回写目录里的有效性。

在 feature-svc 容器里执行：
python -c "from core.models.fit_cross_job import main; main()"
"""
from __future__ import annotations

import os
from datetime import date, datetime
from urllib.parse import unquote, urlparse

from core.models.joint import align_cross, fit_cross

VERSION = "hmm-cross-diag-v1"
SYMBOLS = {
    "equity": "000300.SH",
    "fx": "JY:110253785",
    "y1": "JY:600020005",
    "y5": "JY:600020009",
    "copper": "JY:1030120001",
    "gold": "JY:1330025173",
}


def _ch():
    import clickhouse_connect
    return clickhouse_connect.get_client(
        host=os.getenv("CLICKHOUSE_HOST", "clickhouse"),
        port=int(os.getenv("CLICKHOUSE_PORT", "8123")),
        username=os.getenv("CLICKHOUSE_USER", "regime"),
        password=os.getenv("CLICKHOUSE_PASSWORD", ""),
        database="dwd",
        connect_timeout=5,
        send_receive_timeout=60,
    )


def _mysql():
    import pymysql
    url = os.environ["MYSQL_URL"]
    parsed = urlparse(url)
    return pymysql.connect(
        host=parsed.hostname or "mysql",
        port=parsed.port or 3306,
        user=unquote(parsed.username or "regime"),
        password=unquote(parsed.password or ""),
        database=(parsed.path or "/regime").lstrip("/") or "regime",
        charset="utf8mb4",
        autocommit=True,
    )


def load_series(client) -> dict[str, list[tuple[str, float]]]:
    grouped = {key: [] for key in SYMBOLS}
    for key, code in SYMBOLS.items():
        sql = (
            "SELECT toString(trade_date), close FROM dwd.bar_daily "
            f"WHERE symbol = '{code}' ORDER BY trade_date "
            "SETTINGS max_memory_usage=250000000, max_threads=1"
        )
        result = client.query(sql)
        for trade_date, close in result.result_rows:
            if close is None:
                continue
            grouped[key].append((str(trade_date)[:10], float(close)))
    return grouped


def _write_metrics(client, result: dict) -> None:
    now = datetime.now().replace(microsecond=0)
    rows = [
        (VERSION, "fit", "n_overlap", str(result["n_overlap"]), float(result["n_overlap"]), now),
        (VERSION, "fit", "n_states", "3", 3.0, now),
    ]
    if result.get("oos_is_ratio") is not None:
        rows.append((
            VERSION, "oos", "oos_is_ratio",
            f"{result['oos_is_ratio']:.6f}", float(result["oos_is_ratio"]), now,
        ))
    if result.get("median_duration_days") is not None:
        rows.append((
            VERSION, "persistence", "median_duration_days",
            f"{result['median_duration_days']:.4f}", float(result["median_duration_days"]), now,
        ))
    client.insert(
        "model_metric",
        rows,
        column_names=("model_version", "metric_group", "metric_name", "metric_value", "metric_num", "evaluated_at"),
        database="ads",
    )


def _write_daily(client, daily: list[dict]) -> None:
    now = datetime.now().replace(microsecond=0)
    rows = []
    for item in daily:
        day = date.fromisoformat(item["trade_date"])
        rows.append((
            day,
            VERSION,
            1,
            int(item["hmm_state"]),
            item["regime_label"],
            float(item["posterior"]),
            int(item["wf_state"]),
            float(item["wf_posterior"]),
            float(item["bench_ret"]),
            now,
            datetime(day.year, day.month, day.day, 16, 0, 0),
        ))
    columns = (
        "trade_date", "model_version", "ema_span", "hmm_state", "regime_label",
        "posterior", "wf_state", "wf_posterior", "bench_ret", "computed_at", "available_at",
    )
    for start in range(0, len(rows), 200):
        client.insert("regime_hmm", rows[start:start + 200], column_names=columns, database="ads")


def _write_catalog(result: dict) -> None:
    status = result["effectiveness_status"]
    enabled = 1 if status in {"limited", "effective"} else 0
    conn = _mysql()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE model_catalog SET effectiveness_status=%s, effectiveness_note=%s, "
                "enabled=%s, publish_to=%s "
                "WHERE model_id=%s AND version=%s",
                (
                    status,
                    result["effectiveness_note"],
                    enabled,
                    '["research"]',
                    "model.cross_hmm",
                    VERSION,
                ),
            )
    finally:
        conn.close()


def main() -> None:
    client = _ch()
    series = load_series(client)
    rows = align_cross(series)
    result = fit_cross(rows)
    if result["status"] == "OK":
        _write_daily(client, result["daily"])
        _write_metrics(client, result)
    _write_catalog(result)
    ratio = result.get("oos_is_ratio")
    ratio_text = "—" if ratio is None else f"{ratio:.4f}"
    print(
        f"cross_hmm status={result['effectiveness_status']} "
        f"n={result['n_overlap']} oos_is={ratio_text} "
        f"note={result['effectiveness_note']}"
    )


if __name__ == "__main__":
    main()
