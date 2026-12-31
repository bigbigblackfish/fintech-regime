"""主办方数据的批量状态计算。只读 dwd.gyzq_*，不写行情主表和已有 HMM。

命令：python -m gyzq_model all
"""
from __future__ import annotations

import json
import math
import sys
from collections import defaultdict
from pathlib import Path

try:
    from gyzq_import import _load_missing_env, ch_insert, ch_sql, leading_number, mysql_conn
except ImportError:
    from core.gyzq_import import _load_missing_env, ch_insert, ch_sql, leading_number, mysql_conn

HMM_VERSION = "hmm-gyzq-panel-v1"
CURVE_VERSION = "cn-spread-10y1y-v1"
PCA_VERSION = "pca-gyzq-v1"
SURPRISE_VERSION = "macro-surprise-gyzq-v1"
LIQ_VERSION = "fut-turnover-z-v1"
PROVIDER = "GYZQ"

CLOSE_HMM = ["沪深300", "标普500", "美元指数DXY", "伦敦金现货指数", "COMEX铜期货", "比特币BTC"]
CURVE_YIELDS = ["中国1年国债收益率", "中国5年国债收益率", "中国10年国债收益率", "中国30年国债收益率"]
CN_1Y = "中国1年国债收益率"
CN_5Y = "中国5年国债收益率"
CN_10Y = "中国10年国债收益率"
CN_30Y = "中国30年国债收益率"
US_10Y = "美国10年期国债收益率"
MISSING_BOND = "全球高收益债"
LABELS = ("熊市-高波动", "熊市-低波动", "牛市-高波动", "牛市-低波动", "震荡")
NEWS_IDS = [
    1351314, 1366320, 1395793, 1408686, 1409801, 1410983, 1411093,
    1414212, 1420486, 1421731, 1443493, 1445218, 1563901,
]
NULL_RULE = (
    "收益和收益率变动的首日为空。窗口不满时波动、相关和成交额标准化为空。"
    "利差任一边缺失则为空。预测、前值或实际缺失的公布不进入意外指数。不把空值写成 0。"
)


def repo_root() -> Path:
    env = __import__("os").environ.get("REGIME_REPO_ROOT")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[2]


def step_change(levels: list[float | None], ratio: bool) -> list[float | None]:
    """首日为空。ratio 为真时算收盘比减一，否则算差值。空值保持空值。"""
    out: list[float | None] = [None]
    for i in range(1, len(levels)):
        prev, cur = levels[i - 1], levels[i]
        if prev is None or cur is None or (ratio and prev == 0):
            out.append(None)
        elif ratio:
            out.append(cur / prev - 1.0)
        else:
            out.append(cur - prev)
    return out


def sample_std(values: list[float]) -> float:
    n = len(values)
    if n < 2:
        return 0.0
    mu = sum(values) / n
    var = sum((v - mu) ** 2 for v in values) / (n - 1)
    return math.sqrt(var) if var > 0 else 0.0


def rolling_std(values: list[float | None], window: int) -> list[float | None]:
    out: list[float | None] = []
    for i in range(len(values)):
        if i + 1 < window:
            out.append(None)
            continue
        chunk = values[i + 1 - window:i + 1]
        if any(v is None for v in chunk):
            out.append(None)
        else:
            out.append(sample_std([float(v) for v in chunk]))
    return out


def rolling_z(values: list[float], window: int) -> list[float | None]:
    out: list[float | None] = [None] * len(values)
    for i in range(window - 1, len(values)):
        chunk = values[i + 1 - window:i + 1]
        sd = sample_std(chunk)
        mu = sum(chunk) / window
        out[i] = 0.0 if sd == 0 else (values[i] - mu) / sd
    return out


def quantile_linear(values: list[float], q: float) -> float:
    xs = sorted(values)
    if not xs:
        raise ValueError("empty")
    if len(xs) == 1:
        return float(xs[0])
    pos = q * (len(xs) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(xs) - 1)
    weight = pos - lo
    return xs[lo] * (1 - weight) + xs[hi] * weight


def spread_label(spread: float | None, lo: float, hi: float) -> str:
    if spread is None:
        return ""
    if spread < lo:
        return "倒挂"
    if spread > hi:
        return "陡峭"
    return "平坦"


def liquidity_label(z: float | None) -> str:
    if z is None:
        return ""
    if z < -1:
        return "偏紧"
    if z > 1:
        return "偏松"
    return "正常"


def direction_of(label: str) -> str:
    if "牛" in (label or ""):
        return "多"
    if "熊" in (label or ""):
        return "空"
    return "震荡"


def surprise_value(actual: float | None, forecast: float | None, std: float | None) -> float | None:
    if actual is None or forecast is None or std is None or std == 0:
        return None
    return (actual - forecast) / std


def accept_surprise_row(former, forecast, fact, fact_number) -> bool:
    if former is None or forecast is None or fact is None or fact_number is None:
        return False
    if str(former).strip() == "" or str(forecast).strip() == "" or str(fact).strip() == "":
        return False
    return leading_number(str(forecast)) is not None


def weights_unit(weights: list[float], tol: float = 1e-6) -> bool:
    return abs(sum(w * w for w in weights) - 1.0) < tol


def _log(msg: str) -> None:
    print(msg, flush=True)


def _q(name: str) -> str:
    return "'" + name.replace("\\", "\\\\").replace("'", "\\'") + "'"


def _root_sql(rel: str) -> Path:
    path = repo_root() / rel
    if not path.is_file():
        raise FileNotFoundError(str(path))
    return path


def _statements(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    return [part.strip() for part in text.split(";") if part.strip()]


# ★ 读路径内存封顶 —— 与 base_catalog.py / browser_catalog.py / unstruct_view.py 同一套约束。
#   单查询封顶 250MB、线程数压到 1。少了这两条，ClickHouse 会按服务器默认
#   max_server_memory_usage（1000MB）给查询分配，叠加 mark/uncompressed/query 缓存后
#   触发 "Memory limit (total) exceeded"，整条接口 500 而不是这条查询失败。
#   2026-11-01：主办方结论接口在内存吃紧的机器上稳定复现 500，根因就是漏了这层约束。
_CH_SETTINGS = "SETTINGS max_memory_usage = 250000000, max_threads = 1"


def _ch_scalar(sql: str) -> str:
    return ch_sql(sql + " " + _CH_SETTINGS + " FORMAT TabSeparatedRaw").strip().splitlines()[0].strip()


def _ch_lines(sql: str) -> list[str]:
    text = ch_sql(sql + " " + _CH_SETTINGS + " FORMAT TabSeparatedRaw").strip()
    return [line for line in text.splitlines() if line.strip()]


def _ch_json(sql: str) -> list[dict]:
    text = ch_sql(sql + " " + _CH_SETTINGS + " FORMAT JSONEachRow")
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def _hmm_counts() -> dict[str, int]:
    lines = _ch_lines("SELECT model_version, count() FROM ads.regime_hmm GROUP BY model_version ORDER BY model_version")
    out = {}
    for line in lines:
        version, count = line.split("\t")
        out[version] = int(count)
    return out


def _apply_schema() -> None:
    for stmt in _statements(_root_sql("deploy/clickhouse/15_gyzq_model.sql")):
        ch_sql(stmt)
    conn = mysql_conn()
    try:
        cur = conn.cursor()
        for stmt in _statements(_root_sql("deploy/mysql/init/14_gyzq_model.sql")):
            cur.execute(stmt)
    finally:
        conn.close()


def _truncate_outputs() -> None:
    for table in (
        "dws.gyzq_panel_daily",
        "ads.gyzq_state",
        "ads.gyzq_curve",
        "ads.gyzq_structure",
        "ads.gyzq_surprise",
        "ads.gyzq_surprise_item",
        "ads.gyzq_liquidity",
    ):
        ch_sql(f"TRUNCATE TABLE {table}")


def _insert_monthly(table: str, rows: list[dict]) -> None:
    buckets: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        buckets[row["trade_date"][:7]].append(row)
    for month in sorted(buckets):
        chunk = buckets[month]
        for i in range(0, len(chunk), 4000):
            ch_insert(table, chunk[i:i + 4000])
        _log(f"insert {table} {month} {len(chunk)}")


def _clock(day: str, hm: str) -> str:
    return f"{day} {hm}:00"


def _load_prices(names: list[str]) -> dict[str, list[dict]]:
    sql = (
        "SELECT asset_name, toString(trade_date) AS trade_date, close_value, yield_value "
        "FROM dwd.gyzq_asset_daily WHERE asset_name IN ("
        + ",".join(_q(name) for name in names)
        + ") ORDER BY asset_name, trade_date"
    )
    grouped: dict[str, list[dict]] = defaultdict(list)
    for row in _ch_json(sql):
        grouped[row["asset_name"]].append(row)
    return grouped


def _levels(rows: list[dict], field: str) -> list[float | None]:
    out = []
    for row in rows:
        value = row.get(field)
        out.append(None if value is None else float(value))
    return out


def _panel_rows(grouped: dict[str, list[dict]]) -> list[dict]:
    rows = []
    for name in CLOSE_HMM:
        series = grouped[name]
        levels = _levels(series, "close_value")
        rets = step_change(levels, ratio=True)
        vols = rolling_std(rets, 20)
        for i, src in enumerate(series):
            rows.append({
                "asset_name": name,
                "trade_date": src["trade_date"],
                "value_kind": "close",
                "ret_1d": rets[i],
                "vol_20d": vols[i],
                "yield_level": None,
                "yield_chg": None,
                "available_at": _clock(src["trade_date"], "15:00"),
                "provider_code": PROVIDER,
            })
    for name in CURVE_YIELDS:
        series = grouped[name]
        levels = _levels(series, "yield_value")
        changes = step_change(levels, ratio=False)
        for i, src in enumerate(series):
            rows.append({
                "asset_name": name,
                "trade_date": src["trade_date"],
                "value_kind": "yield",
                "ret_1d": None,
                "vol_20d": None,
                "yield_level": levels[i],
                "yield_chg": changes[i],
                "available_at": _clock(src["trade_date"], "15:00"),
                "provider_code": PROVIDER,
            })
    return rows


def _by_date(panel: list[dict], name: str) -> dict[str, dict]:
    return {row["trade_date"]: row for row in panel if row["asset_name"] == name}


def _fit_hmm(raw_columns: list[list[float]]):
    import numpy as np

    raw = np.column_stack([np.asarray(col, dtype=float) for col in raw_columns])
    mu = raw.mean(axis=0)
    sd = raw.std(axis=0)
    sd[sd < 1e-8] = 1.0
    z = (raw - mu) / sd
    gamma = _em_gamma(z)
    if gamma is None or not np.isfinite(gamma).all():
        return None
    ret = raw[:, 0]
    means, vols = [], []
    for j in range(3):
        weight = gamma[:, j]
        scale = float(weight.sum())
        mean = float((weight * ret).sum() / max(scale, 1e-8))
        var = float((weight * (ret - mean) ** 2).sum() / max(scale, 1e-8))
        means.append(mean)
        vols.append(math.sqrt(max(var, 0.0)))
    order = sorted(range(3), key=lambda j: means[j])
    mid = sorted(vols)[1]
    labels = ["震荡", "震荡", "震荡"]
    labels[order[0]] = "熊市-高波动" if vols[order[0]] >= mid else "熊市-低波动"
    labels[order[-1]] = "牛市-高波动" if vols[order[-1]] >= mid else "牛市-低波动"
    state = gamma.argmax(axis=1)
    posterior = gamma.max(axis=1)
    return {
        "label": [labels[int(s)] for s in state],
        "posterior": [float(p) for p in posterior],
        "state": [int(s) for s in state],
    }


def _em_gamma(z):
    import numpy as np

    n, d = z.shape
    k = 3
    order = np.argsort(z[:, 0])
    means = []
    for i in range(k):
        lo = int(i * n / k)
        hi = max(lo + 1, int((i + 1) * n / k))
        means.append(z[order[lo:hi]].mean(axis=0))
    means = np.vstack(means)
    cov = np.ones((k, d))
    trans = np.full((k, k), 0.03 / (k - 1))
    np.fill_diagonal(trans, 0.97)
    pi = np.full(k, 1.0 / k)
    gamma = np.full((n, k), 1.0 / k)
    for _ in range(25):
        log_b = np.zeros((n, k))
        for j in range(k):
            var = np.maximum(cov[j], 1e-6)
            diff = z - means[j]
            log_b[:, j] = -0.5 * np.sum(np.log(2 * math.pi * var) + diff * diff / var, axis=1)
        gamma, xi = _forward_backward(log_b, trans, pi)
        if not np.isfinite(gamma).all():
            return None
        nk = gamma.sum(axis=0) + 1e-6
        means = (gamma.T @ z) / nk[:, None]
        for j in range(k):
            diff = z - means[j]
            cov[j] = (gamma[:, j][:, None] * diff * diff).sum(axis=0) / nk[j]
        cov = np.maximum(cov, 1e-3)
        pi = gamma[0] / max(float(gamma[0].sum()), 1e-8)
        trans = xi.sum(axis=0)
        trans = trans / np.maximum(trans.sum(axis=1, keepdims=True), 1e-8)
    return gamma


def _forward_backward(log_b, trans, pi):
    import numpy as np

    n, k = log_b.shape
    log_a = np.log(np.maximum(trans, 1e-12))
    log_pi = np.log(np.maximum(pi, 1e-12))
    alpha = np.empty((n, k))
    alpha[0] = log_pi + log_b[0]
    for t in range(1, n):
        alpha[t] = log_b[t] + _logsumexp(alpha[t - 1][:, None] + log_a, axis=0)
    beta = np.zeros((n, k))
    for t in range(n - 2, -1, -1):
        beta[t] = _logsumexp(log_a + log_b[t + 1][None, :] + beta[t + 1][None, :], axis=1)
    gamma = np.exp(alpha + beta - _logsumexp(alpha + beta, axis=1)[:, None])
    xi = np.zeros((n - 1, k, k))
    for t in range(n - 1):
        score = alpha[t][:, None] + log_a + log_b[t + 1][None, :] + beta[t + 1][None, :]
        score = score - _logsumexp(score.ravel(), axis=0)
        xi[t] = np.exp(score)
    return gamma, xi


def _logsumexp(arr, axis: int):
    import numpy as np

    peak = np.max(arr, axis=axis)
    return peak + np.log(np.sum(np.exp(arr - np.expand_dims(peak, axis)), axis=axis))


def _fit_pc1(samples: list[list[float]]) -> tuple[list[float], float]:
    import numpy as np

    x = np.asarray(samples, dtype=float)
    x = x - x.mean(axis=0)
    scale = x.std(axis=0, ddof=1)
    scale[scale < 1e-12] = 1.0
    x = x / scale
    _u, singular, vt = np.linalg.svd(x, full_matrices=False)
    weights = vt[0].astype(float)
    if weights[0] < 0:
        weights = -weights
    explained = float(singular[0] ** 2 / np.sum(singular ** 2))
    return [float(w) for w in weights], explained


def _corr(a: list[float], b: list[float]) -> float | None:
    sa, sb = sample_std(a), sample_std(b)
    if sa == 0 or sb == 0:
        return None
    ma, mb = sum(a) / len(a), sum(b) / len(b)
    cov = sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (len(a) - 1)
    return cov / (sa * sb)


def _mean_abs_corr(window: list[list[float]]) -> float | None:
    width = len(window[0])
    cols = [[row[j] for row in window] for j in range(width)]
    values = []
    for i in range(width):
        for j in range(i + 1, width):
            value = _corr(cols[i], cols[j])
            if value is None:
                return None
            values.append(abs(value))
    return sum(values) / len(values)


def _baseline_version(counts: dict[str, int]) -> str:
    if not counts:
        raise RuntimeError("ads.regime_hmm 没有行，无法对照")
    versions = _ch_lines(
        "SELECT model_version, toString(max(trade_date)), count() "
        "FROM ads.regime_hmm GROUP BY model_version"
    )
    best = None
    for line in versions:
        version, last, count = line.split("\t")
        key = (last, int(count), version)
        if best is None or key > best[0]:
            best = (key, version)
    return best[1]


def _write_mysql(inputs: list[tuple], exclusions: list[tuple]) -> None:
    conn = mysql_conn()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM gyzq_model_input")
        cur.executemany(
            "INSERT INTO gyzq_model_input "
            "(asset_name, value_kind, role, model_versions, note, date_min, date_max, row_count, null_rows) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            inputs,
        )
        cur.execute("DELETE FROM gyzq_model_exclusion")
        cur.executemany(
            "INSERT INTO gyzq_model_exclusion (object_name, reason, detail) VALUES (%s, %s, %s)",
            exclusions,
        )
    finally:
        conn.close()


def _input_row(name, kind, role, versions, note, series, field) -> tuple:
    if not series:
        return (name, kind, role, versions, note, None, None, 0, 0)
    nulls = sum(1 for row in series if row.get(field) is None)
    return (
        name, kind, role, versions, note,
        series[0]["trade_date"], series[-1]["trade_date"], len(series), nulls,
    )


def _surprise_rows() -> tuple[list[dict], list[dict]]:
    sql = (
        "SELECT indicator_name, toString(toDate(occur_at)) AS trade_date, country_code, "
        "former_value, forecast_value, fact_value, fact_number "
        "FROM dwd.gyzq_macro_event "
        "WHERE former_value IS NOT NULL AND former_value != '' "
        "AND forecast_value IS NOT NULL AND forecast_value != '' "
        "AND fact_value IS NOT NULL AND fact_value != '' "
        "AND fact_number IS NOT NULL"
    )
    parsed = []
    for row in _ch_json(sql):
        if not accept_surprise_row(row["former_value"], row["forecast_value"], row["fact_value"], row["fact_number"]):
            continue
        forecast = leading_number(str(row["forecast_value"]))
        parsed.append({
            "indicator_name": row["indicator_name"],
            "trade_date": row["trade_date"],
            "country_code": int(row["country_code"]),
            "actual": float(row["fact_number"]),
            "forecast": float(forecast),
        })
    by_name: dict[str, list[dict]] = defaultdict(list)
    for row in parsed:
        by_name[row["indicator_name"]].append(row)
    kept = []
    for rows in by_name.values():
        gaps = [row["actual"] - row["forecast"] for row in rows]
        if len(gaps) < 2:
            continue
        std = sample_std(gaps)
        if std == 0:
            continue
        for row in rows:
            item = dict(row)
            item["std_value"] = std
            item["surprise"] = (row["actual"] - row["forecast"]) / std
            kept.append(item)
    kept.sort(key=lambda row: (row["trade_date"], row["country_code"], row["indicator_name"]))
    day_no: dict[str, int] = defaultdict(int)
    items = []
    daily: dict[str, list[float]] = defaultdict(list)
    for row in kept:
        no = day_no[row["trade_date"]]
        day_no[row["trade_date"]] += 1
        daily[row["trade_date"]].append(row["surprise"])
        items.append({
            "model_version": SURPRISE_VERSION,
            "trade_date": row["trade_date"],
            "item_no": no,
            "indicator_name": row["indicator_name"],
            "country_code": row["country_code"],
            "actual": row["actual"],
            "forecast": row["forecast"],
            "std_value": row["std_value"],
            "surprise": row["surprise"],
            "available_at": _clock(row["trade_date"], "00:00"),
        })
    days = []
    for day in sorted(daily):
        days.append({
            "model_version": SURPRISE_VERSION,
            "trade_date": day,
            "surprise_sum": sum(daily[day]),
            "n_used": len(daily[day]),
            "available_at": _clock(day, "00:00"),
        })
    return days, items


def run() -> None:
    _load_missing_env()
    trace = None
    try:
        from core.run_log import emit, shanghai_log_date
        import uuid as _uuid

        trace = f"gyzq-model-{shanghai_log_date().isoformat().replace('-', '')}-{_uuid.uuid4().hex[:8]}"
        emit("gyzq", "INFO", "model_start", "主办方建模开始", trace_id=trace, actor="gyzq-model", status="RUNNING", write_minio=False)
    except Exception:  # noqa: BLE001
        pass
    before = _hmm_counts()
    _log(f"hmm before {before}")
    names = CLOSE_HMM + CURVE_YIELDS + [US_10Y]
    grouped = _load_prices(names)
    for name in CLOSE_HMM + CURVE_YIELDS:
        if not grouped.get(name):
            raise RuntimeError(f"缺少入模序列 {name}")
    panel = _panel_rows(grouped)
    close_maps = {name: _by_date(panel, name) for name in CLOSE_HMM}
    yield_maps = {name: _by_date(panel, name) for name in CURVE_YIELDS}
    sets = []
    for name in CLOSE_HMM:
        sets.append({day for day, row in close_maps[name].items() if row["ret_1d"] is not None})
    sets.append({day for day, row in yield_maps[CN_10Y].items() if row["yield_chg"] is not None})
    common = set.intersection(*sets) if sets else set()
    if not common:
        raise RuntimeError("七个观测没有共同交易日")
    common_days = sorted(common)
    _log(f"common {len(common_days)} {common_days[0]} {common_days[-1]}")
    columns = []
    for name in CLOSE_HMM:
        columns.append([close_maps[name][day]["ret_1d"] for day in common_days])
    columns.append([yield_maps[CN_10Y][day]["yield_chg"] for day in common_days])
    fitted = _fit_hmm(columns)
    if fitted is None:
        raise RuntimeError("HMM 不收敛，未写入 hmm-gyzq-panel-v1")
    if any(label not in LABELS for label in fitted["label"]):
        raise RuntimeError("HMM 标签超出约定集合")
    if any(not (0 < p <= 1) for p in fitted["posterior"]):
        raise RuntimeError("HMM 后验不在 (0, 1]")
    state_rows = []
    for i, day in enumerate(common_days):
        state_rows.append({
            "model_version": HMM_VERSION,
            "trade_date": day,
            "regime_label": fitted["label"][i],
            "posterior": fitted["posterior"][i],
            "hmm_state": fitted["state"][i],
            "available_at": _clock(day, "15:00"),
        })

    y1, y10 = yield_maps[CN_1Y], yield_maps[CN_10Y]
    y5, y30 = yield_maps[CN_5Y], yield_maps[CN_30Y]
    union = sorted(set(y1) | set(y10))
    spreads = []
    for day in union:
        a, b = y10.get(day), y1.get(day)
        if not a or not b or a["yield_level"] is None or b["yield_level"] is None:
            spreads.append(None)
        else:
            spreads.append(a["yield_level"] - b["yield_level"])
    realized = [value for value in spreads if value is not None]
    if len(realized) < 3:
        raise RuntimeError("中国10年与1年的重叠不足")
    cut_lo, cut_hi = quantile_linear(realized, 1 / 3), quantile_linear(realized, 2 / 3)
    last_spread = max(day for day, value in zip(union, spreads) if value is not None)
    curve_rows = []
    for day, spread in zip(union, spreads):
        if day > last_spread:
            continue
        curve_rows.append({
            "model_version": CURVE_VERSION,
            "trade_date": day,
            "spread_10y_1y": spread,
            "yield_1y": None if day not in y1 else y1[day]["yield_level"],
            "yield_5y": None if day not in y5 else y5[day]["yield_level"],
            "yield_10y": None if day not in y10 else y10[day]["yield_level"],
            "yield_30y": None if day not in y30 else y30[day]["yield_level"],
            "label": spread_label(spread, cut_lo, cut_hi),
            "cut_lo": cut_lo,
            "cut_hi": cut_hi,
            "leg_10y": CN_10Y,
            "leg_1y": CN_1Y,
            "available_at": _clock(day, "15:00"),
        })

    complete = []
    all_dates = set()
    for name in CLOSE_HMM:
        all_dates.update(close_maps[name])
    for day in sorted(all_dates):
        values = []
        ok = True
        for name in CLOSE_HMM:
            row = close_maps[name].get(day)
            if not row or row["ret_1d"] is None:
                ok = False
                break
            values.append(row["ret_1d"])
        if ok:
            complete.append((day, values))
    if len(complete) < 30:
        raise RuntimeError("六个收盘收益的完整样本不足")
    weights, explained = _fit_pc1([values for _day, values in complete])
    if not weights_unit(weights) or not (0 < explained <= 1):
        raise RuntimeError("主成分权重或解释方差异常")
    corr_by_day = {}
    for i, (day, _values) in enumerate(complete):
        corr_by_day[day] = None if i < 59 else _mean_abs_corr([values for _d, values in complete[i - 59:i + 1]])
    last_complete = complete[-1][0]
    structure_rows = []
    for day in sorted(all_dates):
        if day > last_complete:
            continue
        present = day in corr_by_day
        for j, name in enumerate(CLOSE_HMM):
            structure_rows.append({
                "model_version": PCA_VERSION,
                "trade_date": day,
                "asset_name": name,
                "weight": weights[j] if present else None,
                "explained_var": explained if present else None,
                "mean_abs_corr_60": corr_by_day.get(day) if present else None,
                "available_at": _clock(day, "15:00"),
            })

    _log("surprise query")
    surprise_days, surprise_items = _surprise_rows()
    if not surprise_days or len(surprise_items) >= 185753:
        raise RuntimeError("宏观意外入模条数异常")
    wide = sum(1 for row in surprise_items if row["country_code"] > 255)
    if wide <= 0:
        raise RuntimeError("入模明细里没有大于 255 的国家编码")

    fut = _ch_json(
        "SELECT toString(trade_date) AS trade_date, turnover_trillion "
        "FROM dwd.gyzq_fut_turnover ORDER BY trade_date"
    )
    if len(fut) != 1924:
        raise RuntimeError(f"期货成交额行数 {len(fut)}")
    turns = [float(row["turnover_trillion"]) for row in fut]
    zs = rolling_z(turns, 60)
    liq_rows = []
    for i, row in enumerate(fut):
        liq_rows.append({
            "model_version": LIQ_VERSION,
            "trade_date": row["trade_date"],
            "turnover_trillion": turns[i],
            "zscore": zs[i],
            "label": liquidity_label(zs[i]),
            "available_at": _clock(row["trade_date"], "15:00"),
        })

    baseline = _baseline_version(before)
    base_rows = _ch_json(
        "SELECT toString(trade_date) AS trade_date, regime_label FROM ads.regime_hmm FINAL "
        f"WHERE model_version = {_q(baseline)}"
    )
    base_map = {row["trade_date"]: row["regime_label"] for row in base_rows}
    both = [day for day in common_days if day in base_map]
    if not both:
        raise RuntimeError("与沪深300 HMM 没有重叠交易日")
    panel_label = {row["trade_date"]: row["regime_label"] for row in state_rows}
    matches = sum(1 for day in both if direction_of(panel_label[day]) == direction_of(base_map[day]))
    agree = matches / len(both)
    metrics = [
        _metric(HMM_VERSION, "agree_rate_vs_hs300_hmm", agree),
        _metric(HMM_VERSION, "overlap_days", float(len(both))),
        _metric(HMM_VERSION, "baseline_model_version", text=baseline),
        _metric(HMM_VERSION, "common_days", float(len(common_days))),
        _metric(HMM_VERSION, "hmm_rows_before", text=json.dumps(before, ensure_ascii=False)),
        _metric(CURVE_VERSION, "spread_cut_lo", cut_lo),
        _metric(CURVE_VERSION, "spread_cut_hi", cut_hi),
        _metric(PCA_VERSION, "pca_explained_var", explained),
        _metric(SURPRISE_VERSION, "surprise_items", float(len(surprise_items))),
        _metric(LIQ_VERSION, "liquidity_rows", float(len(liq_rows))),
    ]

    inputs = []
    for name in CLOSE_HMM:
        inputs.append(_input_row(
            name, "close", "hmm_obs", f"{HMM_VERSION},{PCA_VERSION}", "",
            grouped[name], "close_value",
        ))
    inputs.append(_input_row(CN_10Y, "yield", "hmm_obs", HMM_VERSION, "用收益率日变动", grouped[CN_10Y], "yield_value"))
    for name in CURVE_YIELDS:
        inputs.append(_input_row(name, "yield", "curve", CURVE_VERSION, "", grouped[name], "yield_value"))
    inputs.append(_input_row(US_10Y, "yield", "reference", "", "不作为中国曲线的一条腿", grouped.get(US_10Y, []), "yield_value"))
    inputs.append((MISSING_BOND, "none", "excluded", "", "源状态缺失，价格 0 行", None, None, 0, 0))
    exclusions = [
        (MISSING_BOND, "源状态缺失，价格 0 行", "不补 H0A0.GI 或 IGHY.L"),
        ("X01-X31", "无经济含义。X06 在 2000-02-03 至 2015-04-03 有 11443 个空值", "本轮不入模"),
        ("新闻标记位", "标记位为 1 的 5440 行，含义未定义", "不用它过滤或打标签"),
        ("新闻正文U+FFFD", "13 篇正文含源生替换符", ",".join(str(item) for item in NEWS_IDS)),
        ("资金流研报", "1000 篇未做加入后状态是否改变的对照", "本轮不入模"),
    ]

    _log("schema")
    _apply_schema()
    _truncate_outputs()
    _insert_monthly("dws.gyzq_panel_daily", panel)
    _insert_monthly("ads.gyzq_state", state_rows)
    _insert_monthly("ads.gyzq_curve", curve_rows)
    _insert_monthly("ads.gyzq_structure", structure_rows)
    _insert_monthly("ads.gyzq_surprise", surprise_days)
    _insert_monthly("ads.gyzq_surprise_item", surprise_items)
    _insert_monthly("ads.gyzq_liquidity", liq_rows)
    ch_insert("ads.model_metric", metrics)
    _write_mysql(inputs, exclusions)
    after = _hmm_counts()
    if after != before:
        raise RuntimeError(f"ads.regime_hmm 行数变化 {before} -> {after}")
    _log("run done")
    if trace:
        try:
            from core.run_log import emit

            emit(
                "gyzq", "INFO", "model_done",
                f"主办方建模完成 panel={len(panel)} hmm={HMM_VERSION}",
                trace_id=trace, actor="gyzq-model", status="SUCCEEDED", write_minio=False,
            )
        except Exception:  # noqa: BLE001
            pass


def _metric(version: str, name: str, num: float | None = None, text: str | None = None) -> dict:
    return {
        "model_version": version,
        "metric_group": "gyzq",
        "metric_name": name,
        "metric_value": text if text is not None else repr(num),
        "metric_num": num,
    }


def _metric_map(version: str) -> dict[str, dict]:
    rows = _ch_json(
        "SELECT metric_name, metric_value, metric_num, toString(evaluated_at) AS evaluated_at "
        "FROM ads.model_metric WHERE model_version = "
        + _q(version)
        + " AND metric_group = 'gyzq' ORDER BY evaluated_at DESC"
    )
    out = {}
    for row in rows:
        out.setdefault(row["metric_name"], row)
    return out


def _fail(errors: list[str], message: str) -> None:
    errors.append(message)


def verify() -> dict:
    _load_missing_env()
    errors: list[str] = []
    report: dict = {}
    expected = {
        "gyzq_ods.asset_price": 314318,
        "gyzq_ods.indicator_set1": 292949,
        "gyzq_ods.macro_event_calendar": 185753,
        "gyzq_ods.news_corpus": 900704,
        "gyzq_ods.social_tweet": 41413,
        "gyzq_ods.fut_daily_turnover": 1924,
    }
    counts = {}
    for table, want in expected.items():
        got = int(_ch_scalar(f"SELECT count() FROM {table}"))
        counts[table] = got
        if got != want:
            _fail(errors, f"{table} {got} != {want}")
    hy = int(_ch_scalar("SELECT count() FROM gyzq_ods.asset_price WHERE asset_name = '全球高收益债'"))
    counts["全球高收益债"] = hy
    if hy != 0:
        _fail(errors, "全球高收益债价格不为 0")
    conn = mysql_conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM gyzq_wechat_article")
        wechat = int(cur.fetchone()[0])
        cur.execute("SELECT COUNT(*) FROM gyzq_asset_code")
        codes = int(cur.fetchone()[0])
        cur.execute("SELECT COUNT(*), COALESCE(SUM(byte_size),0) FROM gyzq_research_doc")
        research_rows, research_bytes = cur.fetchone()
        cur.execute(
            "SELECT asset_name, value_kind, role, model_versions, date_min, date_max, row_count, null_rows "
            "FROM gyzq_model_input"
        )
        inputs = cur.fetchall()
        cur.execute("SELECT object_name, reason, detail FROM gyzq_model_exclusion")
        exclusions = cur.fetchall()
    finally:
        conn.close()
    counts["wechat"] = wechat
    counts["asset_code"] = codes
    counts["research_rows"] = int(research_rows)
    counts["research_bytes"] = int(research_bytes)
    if wechat != 7218 or codes != 40 or int(research_rows) != 1000 or int(research_bytes) != 6042982:
        _fail(errors, f"mysql 备查不符 wechat={wechat} codes={codes} research={research_rows}/{research_bytes}")
    report["g0"] = counts
    report["hmm_now"] = _hmm_counts()
    if report["hmm_now"].get("hmm-gauss-diag-v2") != 707:
        _fail(errors, f"hmm 行数 {report['hmm_now']}")

    by_key = {(row[0], row[2]): row for row in inputs}
    for name in CLOSE_HMM:
        row = by_key.get((name, "hmm_obs"))
        if not row or row[1] != "close" or int(row[7] or 0) != 0 or int(row[6] or 0) <= 0:
            _fail(errors, f"close 清单异常 {name} {row}")
    for name in CURVE_YIELDS:
        row = by_key.get((name, "curve"))
        if not row or row[1] != "yield" or int(row[7] or 0) != 0 or int(row[6] or 0) <= 0:
            _fail(errors, f"yield 清单异常 {name} {row}")
    bond = by_key.get((MISSING_BOND, "excluded"))
    us = by_key.get((US_10Y, "reference"))
    if not bond or bond[2] != "excluded":
        _fail(errors, "全球高收益债未标为 excluded")
    if not us or "中国曲线的一条腿" in (us[2] or "") or "中国曲线的一条腿" in (us[3] or ""):
        _fail(errors, f"美国10年角色异常 {us}")
    report["inputs"] = [
        {"name": row[0], "kind": row[1], "role": row[2], "min": str(row[4]), "max": str(row[5]), "rows": row[6], "nulls": row[7]}
        for row in inputs
    ]
    y1 = by_key[(CN_1Y, "curve")]
    y10 = by_key[(CN_10Y, "curve")]
    if str(y1[4]) > str(y10[5]) or str(y10[4]) > str(y1[5]):
        _fail(errors, "中国1年与10年日期没有重叠")

    tables = [
        "dws.gyzq_panel_daily", "ads.gyzq_state", "ads.gyzq_curve",
        "ads.gyzq_structure", "ads.gyzq_surprise", "ads.gyzq_liquidity",
    ]
    report["tables"] = {table: int(_ch_scalar(
        "SELECT count() FROM system.tables WHERE concat(database, '.', name) = " + _q(table)
    )) for table in tables}
    if any(value != 1 for value in report["tables"].values()):
        _fail(errors, f"缺表 {report['tables']}")

    hy_panel = int(_ch_scalar("SELECT count() FROM dws.gyzq_panel_daily WHERE asset_name = " + _q(MISSING_BOND)))
    if hy_panel != 0:
        _fail(errors, "面板含全球高收益债")
    mixed = int(_ch_scalar(
        "SELECT count() FROM dws.gyzq_panel_daily WHERE "
        "(value_kind = 'close' AND (yield_level IS NOT NULL OR yield_chg IS NOT NULL)) "
        "OR (value_kind = 'yield' AND (ret_1d IS NOT NULL OR vol_20d IS NOT NULL))"
    ))
    if mixed != 0:
        _fail(errors, f"close 与 yield 写进同一行 {mixed}")
    hs = _ch_json(
        "SELECT toString(trade_date) AS trade_date, close_value FROM dwd.gyzq_asset_daily "
        "WHERE asset_name = '沪深300' ORDER BY trade_date"
    )
    panel_hs = _ch_json(
        "SELECT toString(trade_date) AS trade_date, ret_1d, vol_20d FROM dws.gyzq_panel_daily "
        "WHERE asset_name = '沪深300' ORDER BY trade_date"
    )
    if len(hs) != len(panel_hs) or len(hs) < 2:
        _fail(errors, "沪深300面板行数与清洗层不一致")
    else:
        rets = step_change([float(row["close_value"]) for row in hs], ratio=True)
        vols = rolling_std(rets, 20)
        max_ret = 0.0
        for src, got, ret, vol in zip(hs, panel_hs, rets, vols):
            if got["ret_1d"] is None:
                if ret is not None:
                    _fail(errors, f"沪深300收益空值不符 {src['trade_date']}")
                    break
            elif abs(float(got["ret_1d"]) - float(ret)) > 1e-10:
                max_ret = max(max_ret, abs(float(got["ret_1d"]) - float(ret)))
            if (got["vol_20d"] is None) != (vol is None):
                _fail(errors, f"沪深300波动空值不符 {src['trade_date']}")
                break
            if got["vol_20d"] is not None and abs(float(got["vol_20d"]) - float(vol)) > 1e-8:
                _fail(errors, f"沪深300波动数值不符 {src['trade_date']}")
                break
        if max_ret > 1e-10:
            _fail(errors, f"沪深300收益最大差 {max_ret}")
        report["hs300_spot"] = {
            "date": hs[1]["trade_date"],
            "ret": panel_hs[1]["ret_1d"],
            "hand": rets[1],
        }
    null_ret = int(_ch_scalar(
        "SELECT count() FROM dws.gyzq_panel_daily WHERE value_kind = 'close' AND ret_1d IS NULL"
    ))
    if null_ret != len(CLOSE_HMM):
        _fail(errors, f"空收益行数 {null_ret} != {len(CLOSE_HMM)}")
    y10_panel = int(_ch_scalar(
        "SELECT count() FROM dws.gyzq_panel_daily WHERE asset_name = "
        + _q(CN_10Y) + " AND yield_level IS NOT NULL"
    ))
    y10_dwd = int(_ch_scalar(
        "SELECT count() FROM dwd.gyzq_asset_daily WHERE asset_name = "
        + _q(CN_10Y) + " AND yield_value IS NOT NULL"
    ))
    if y10_panel != y10_dwd:
        _fail(errors, f"中国10年收益率行数 {y10_panel} != {y10_dwd}")
    report["panel"] = {"null_ret": null_ret, "y10": y10_panel}

    state = _ch_json(
        "SELECT toString(trade_date) AS trade_date, regime_label, posterior, toString(available_at) AS available_at "
        "FROM ads.gyzq_state FINAL WHERE model_version = " + _q(HMM_VERSION) + " ORDER BY trade_date"
    )
    bad_label = [row["regime_label"] for row in state if row["regime_label"] not in LABELS]
    bad_post = [row for row in state if not (0 < float(row["posterior"]) <= 1)]
    if bad_label or bad_post or len(state) != len({row["trade_date"] for row in state}):
        _fail(errors, f"HMM 结果异常 rows={len(state)} bad_label={len(bad_label)} bad_post={len(bad_post)}")
    if any("15:00:00" not in row["available_at"] for row in state[:1]):
        _fail(errors, f"HMM available_at {state[:1]}")
    report["hmm"] = {
        "rows": len(state),
        "min": state[0]["trade_date"] if state else None,
        "max": state[-1]["trade_date"] if state else None,
        "posterior_min": min(float(row["posterior"]) for row in state) if state else None,
        "posterior_max": max(float(row["posterior"]) for row in state) if state else None,
    }

    curve = _ch_json(
        "SELECT toString(trade_date) AS trade_date, spread_10y_1y, label, cut_lo, cut_hi, "
        "yield_1y, yield_10y, leg_10y, leg_1y FROM ads.gyzq_curve FINAL WHERE model_version = "
        + _q(CURVE_VERSION) + " ORDER BY trade_date"
    )
    us_legs = sum(1 for row in curve if "美国" in (row["leg_10y"] or "") or "美国" in (row["leg_1y"] or ""))
    if us_legs:
        _fail(errors, "中国利差使用了美国收益率")
    labeled = [row for row in curve if row["spread_10y_1y"] is not None]
    unlabeled = [row for row in curve if row["spread_10y_1y"] is None]
    if any(row["label"] for row in unlabeled):
        _fail(errors, "空利差仍有标签")
    counts_label = {name: sum(1 for row in labeled if row["label"] == name) for name in ("倒挂", "平坦", "陡峭")}
    if sum(counts_label.values()) != len(labeled):
        _fail(errors, f"利差标签不全 {counts_label} / {len(labeled)}")
    if labeled:
        spot = labeled[len(labeled) // 2]
        hand = float(spot["yield_10y"]) - float(spot["yield_1y"])
        if abs(hand - float(spot["spread_10y_1y"])) > 1e-8:
            _fail(errors, f"利差手算不符 {spot['trade_date']} {hand} {spot['spread_10y_1y']}")
        report["curve_spot"] = {"date": spot["trade_date"], "spread": spot["spread_10y_1y"], "hand": hand}
    report["curve"] = {"rows": len(curve), "labeled": len(labeled), "labels": counts_label,
                       "cut_lo": labeled[0]["cut_lo"] if labeled else None,
                       "cut_hi": labeled[0]["cut_hi"] if labeled else None}

    sq = _ch_lines(
        "SELECT toString(trade_date), sum(weight * weight), count() FROM ads.gyzq_structure FINAL "
        "WHERE model_version = " + _q(PCA_VERSION) + " AND weight IS NOT NULL "
        "GROUP BY trade_date HAVING abs(sum(weight * weight) - 1) >= 1e-6 OR count() != 6"
    )
    if sq:
        _fail(errors, f"主成分权重平方和异常 {sq[:3]}")
    ev = _ch_lines(
        "SELECT min(explained_var), max(explained_var) FROM ads.gyzq_structure FINAL "
        "WHERE model_version = " + _q(PCA_VERSION) + " AND explained_var IS NOT NULL"
    )
    if ev:
        lo_s, hi_s = ev[0].split("\t")
        if float(lo_s) <= 0 or float(hi_s) > 1 or abs(float(lo_s) - float(hi_s)) > 1e-12:
            _fail(errors, f"解释方差异常 {ev[0]}")
        report["pca_explained"] = float(hi_s)
    names = _ch_lines(
        "SELECT DISTINCT asset_name FROM ads.gyzq_structure FINAL WHERE model_version = " + _q(PCA_VERSION)
        + " ORDER BY asset_name"
    )
    if names != sorted(CLOSE_HMM):
        _fail(errors, f"主成分名称 {names}")
    zero_as_empty = int(_ch_scalar(
        "SELECT count() FROM ads.gyzq_structure FINAL WHERE model_version = " + _q(PCA_VERSION)
        + " AND weight IS NULL AND explained_var = 0"
    ))
    if zero_as_empty:
        _fail(errors, "空样本的主成分被写成 0")

    items = int(_ch_scalar("SELECT count() FROM ads.gyzq_surprise_item FINAL WHERE model_version = " + _q(SURPRISE_VERSION)))
    wide = int(_ch_scalar(
        "SELECT count() FROM ads.gyzq_surprise_item FINAL WHERE model_version = "
        + _q(SURPRISE_VERSION) + " AND country_code > 255"
    ))
    null_item = int(_ch_scalar(
        "SELECT count() FROM ads.gyzq_surprise_item FINAL WHERE model_version = "
        + _q(SURPRISE_VERSION) + " AND (forecast IS NULL OR actual IS NULL)"
    ))
    used = int(_ch_scalar(
        "SELECT sum(n_used) FROM ads.gyzq_surprise FINAL WHERE model_version = " + _q(SURPRISE_VERSION)
    ))
    if items >= 185753 or items <= 0 or wide <= 0 or null_item != 0 or used != items:
        _fail(errors, f"意外明细 items={items} wide={wide} nulls={null_item} used={used}")
    sample = _ch_json(
        "SELECT indicator_name, actual, forecast, std_value, surprise FROM ads.gyzq_surprise_item FINAL "
        "WHERE model_version = " + _q(SURPRISE_VERSION) + " ORDER BY trade_date, item_no LIMIT 1"
    )
    if sample:
        row = sample[0]
        hand = (float(row["actual"]) - float(row["forecast"])) / float(row["std_value"])
        if abs(hand - float(row["surprise"])) > 1e-8:
            _fail(errors, f"意外手算不符 {hand} {row['surprise']}")
        report["surprise_spot"] = {"name": row["indicator_name"], "surprise": row["surprise"], "hand": hand}
    report["surprise"] = {"items": items, "wide_country": wide, "days": int(_ch_scalar(
        "SELECT count() FROM ads.gyzq_surprise FINAL WHERE model_version = " + _q(SURPRISE_VERSION)
    ))}

    liq_n = int(_ch_scalar("SELECT count() FROM ads.gyzq_liquidity FINAL WHERE model_version = " + _q(LIQ_VERSION)))
    z_null = int(_ch_scalar(
        "SELECT count() FROM ads.gyzq_liquidity FINAL WHERE model_version = "
        + _q(LIQ_VERSION) + " AND zscore IS NULL"
    ))
    if liq_n != 1924 or z_null < 59:
        _fail(errors, f"流动性 rows={liq_n} null_z={z_null}")
    fut = _ch_json(
        "SELECT toString(trade_date) AS trade_date, turnover_trillion FROM dwd.gyzq_fut_turnover ORDER BY trade_date"
    )
    stored_z = _ch_json(
        "SELECT toString(trade_date) AS trade_date, zscore, label FROM ads.gyzq_liquidity FINAL "
        "WHERE model_version = " + _q(LIQ_VERSION) + " ORDER BY trade_date"
    )
    hand_z = rolling_z([float(row["turnover_trillion"]) for row in fut], 60)
    max_z = 0.0
    for src, got, hand in zip(fut, stored_z, hand_z):
        if (got["zscore"] is None) != (hand is None):
            _fail(errors, f"流动性空值不符 {src['trade_date']}")
            break
        if hand is not None and abs(float(got["zscore"]) - hand) > 1e-8:
            max_z = max(max_z, abs(float(got["zscore"]) - hand))
        if got["label"] != liquidity_label(None if got["zscore"] is None else float(got["zscore"])):
            _fail(errors, f"流动性标签不符 {src['trade_date']}")
            break
    if max_z > 1e-8:
        _fail(errors, f"流动性最大差 {max_z}")
    report["liquidity"] = {"rows": liq_n, "null_z": z_null, "max_abs_diff": max_z,
                           "spot_date": stored_z[59]["trade_date"] if len(stored_z) > 59 else None,
                           "spot_z": stored_z[59]["zscore"] if len(stored_z) > 59 else None}

    metrics = _metric_map(HMM_VERSION)
    baseline = (metrics.get("baseline_model_version") or {}).get("metric_value")
    base_rows = _ch_json(
        "SELECT toString(trade_date) AS trade_date, regime_label FROM ads.regime_hmm FINAL WHERE model_version = "
        + _q(baseline or "")
    )
    base_map = {row["trade_date"]: row["regime_label"] for row in base_rows}
    both = [row for row in state if row["trade_date"] in base_map]
    matches = sum(1 for row in both if direction_of(row["regime_label"]) == direction_of(base_map[row["trade_date"]]))
    rate = matches / len(both) if both else None
    stored_rate = metrics.get("agree_rate_vs_hs300_hmm", {}).get("metric_num")
    stored_n = metrics.get("overlap_days", {}).get("metric_num")
    if not both or stored_rate is None or abs(float(stored_rate) - rate) > 1e-6 or int(float(stored_n)) != len(both):
        _fail(errors, f"同向比例不符 stored={stored_rate}/{stored_n} hand={rate}/{len(both)}")
    report["agree"] = {"rate": rate, "overlap": len(both), "baseline": baseline, "matches": matches}

    found = {row[0]: row for row in exclusions}
    for name in ("全球高收益债", "X01-X31", "新闻标记位", "新闻正文U+FFFD", "资金流研报"):
        if name not in found:
            _fail(errors, f"未入模缺少 {name}")
    detail = (found.get("新闻正文U+FFFD") or [None, None, ""])[2] or ""
    ids = [int(part) for part in detail.split(",") if part]
    if ids != NEWS_IDS:
        _fail(errors, f"新闻编号不符 {ids}")
    report["exclusions"] = list(found)
    report["errors"] = errors
    report["ok"] = not errors
    return report


def _fmt(value, digits: int) -> str | None:
    if value is None:
        return None
    return f"{float(value):.{digits}f}"


def _one(sql: str) -> dict | None:
    rows = _ch_json(sql)
    if not rows:
        return None
    row = rows[0]
    if "as_of" in row:
        row["trade_date"] = row["as_of"]
    return row


def load_conclusions() -> dict:
    """只读最新结论。不写库。"""
    _load_missing_env()
    metrics = _metric_map(HMM_VERSION)
    baseline = (metrics.get("baseline_model_version") or {}).get("metric_value") or ""
    agree = (metrics.get("agree_rate_vs_hs300_hmm") or {}).get("metric_num")
    overlap = (metrics.get("overlap_days") or {}).get("metric_num")
    state = _one(
        "SELECT regime_label, posterior, toString(trade_date) AS as_of, toString(available_at) AS available_at "
        "FROM ads.gyzq_state FINAL WHERE model_version = " + _q(HMM_VERSION)
        + " ORDER BY trade_date DESC LIMIT 1"
    )
    if not state or agree is None or not baseline:
        return {"status": "NO_DATA", "message": "国元数据模型尚未写入"}
    base = _one(
        "SELECT regime_label FROM ads.regime_hmm FINAL WHERE model_version = " + _q(baseline)
        + " AND trade_date = toDate(" + _q(state["trade_date"]) + ")"
    )
    baseline_label = base["regime_label"] if base else ""
    if baseline_label:
        same = direction_of(state["regime_label"]) == direction_of(baseline_label)
        day_text = f"截至日与沪深300现有状态（{baseline_label}）{'同向' if same else '不同向'}"
    else:
        same = None
        day_text = "截至日没有沪深300现有状态可对照"
    hmm_sentence = (
        f"跨资产三状态为{state['regime_label']}，后验{_fmt(state['posterior'], 4)}，截至{state['trade_date']}。"
        f"{day_text}。重叠{int(float(overlap))}个交易日，同向比例{_fmt(agree, 4)}。对照版本{baseline}。"
    )
    curve = _one(
        "SELECT toString(trade_date) AS as_of, spread_10y_1y, label, cut_lo, cut_hi, "
        "yield_5y, yield_30y, toString(available_at) AS available_at "
        "FROM ads.gyzq_curve FINAL WHERE model_version = " + _q(CURVE_VERSION)
        + " AND label != '' ORDER BY trade_date DESC LIMIT 1"
    )
    weights = _ch_json(
        "SELECT asset_name, weight, explained_var, mean_abs_corr_60, toString(trade_date) AS as_of, "
        "toString(available_at) AS available_at FROM ads.gyzq_structure FINAL WHERE model_version = "
        + _q(PCA_VERSION) + " AND weight IS NOT NULL AND trade_date = ("
        "SELECT max(trade_date) FROM ads.gyzq_structure WHERE model_version = " + _q(PCA_VERSION)
        + " AND weight IS NOT NULL) ORDER BY asset_name"
    )
    surprise = _one(
        "SELECT toString(trade_date) AS as_of, surprise_sum, n_used, toString(available_at) AS available_at "
        "FROM ads.gyzq_surprise FINAL WHERE model_version = " + _q(SURPRISE_VERSION)
        + " ORDER BY trade_date DESC LIMIT 1"
    )
    liquid = _one(
        "SELECT toString(trade_date) AS as_of, zscore, label, toString(available_at) AS available_at "
        "FROM ads.gyzq_liquidity FINAL WHERE model_version = " + _q(LIQ_VERSION)
        + " AND label != '' ORDER BY trade_date DESC LIMIT 1"
    )
    if not curve or not weights or not surprise or not liquid:
        return {"status": "NO_DATA", "message": "国元数据模型结果不完整"}
    explained = weights[0]["explained_var"]
    corr = weights[0]["mean_abs_corr_60"]
    corr_text = "为空" if corr is None else _fmt(corr, 6)
    conn = mysql_conn()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT asset_name, value_kind, role, date_min, date_max, row_count, null_rows "
            "FROM gyzq_model_input ORDER BY role, asset_name"
        )
        inputs = [
            {"asset_name": r[0], "value_kind": r[1], "role": r[2], "date_min": str(r[3]),
             "date_max": str(r[4]), "row_count": r[5], "null_rows": r[6]}
            for r in cur.fetchall()
        ]
        cur.execute("SELECT object_name, reason, detail FROM gyzq_model_exclusion ORDER BY object_name")
        excluded = [{"object_name": r[0], "reason": r[1], "detail": r[2]} for r in cur.fetchall()]
    finally:
        conn.close()
    return {
        "status": "OK",
        "null_rule": NULL_RULE,
        "hmm": {
            "model_version": HMM_VERSION,
            "as_of": state["trade_date"],
            "label": state["regime_label"],
            "posterior": state["posterior"],
            "posterior_text": _fmt(state["posterior"], 4),
            "available_at": state["available_at"],
            "agree_rate": agree,
            "agree_rate_text": _fmt(agree, 4),
            "overlap_days": int(float(overlap)),
            "baseline_model_version": baseline,
            "baseline_label": baseline_label,
            "same_direction": same,
            "sentence": hmm_sentence,
        },
        "curve": {
            "model_version": CURVE_VERSION,
            "as_of": curve["trade_date"],
            "spread": curve["spread_10y_1y"],
            "spread_text": _fmt(curve["spread_10y_1y"], 6),
            "label": curve["label"],
            "cut_lo": curve["cut_lo"],
            "cut_hi": curve["cut_hi"],
            "cut_lo_text": _fmt(curve["cut_lo"], 6),
            "cut_hi_text": _fmt(curve["cut_hi"], 6),
            "yield_5y_text": _fmt(curve["yield_5y"], 6),
            "yield_30y_text": _fmt(curve["yield_30y"], 6),
            "available_at": curve["available_at"],
            "sentence": (
                f"中国10年减1年利差为{_fmt(curve['spread_10y_1y'], 6)}，截至{curve['trade_date']}，"
                f"状态为{curve['label']}。历史三分位切点{_fmt(curve['cut_lo'], 6)}与{_fmt(curve['cut_hi'], 6)}。"
            ),
        },
        "structure": {
            "model_version": PCA_VERSION,
            "as_of": weights[0]["as_of"],
            "explained_var": explained,
            "explained_text": _fmt(explained, 6),
            "mean_abs_corr_60_text": None if corr is None else _fmt(corr, 6),
            "available_at": weights[0]["available_at"],
            "weights": [
                {"asset_name": row["asset_name"], "weight": row["weight"], "weight_text": _fmt(row["weight"], 6)}
                for row in weights
            ],
            "sentence": (
                f"六个收盘收益的第一主成分解释方差为{_fmt(explained, 6)}，截至{weights[0]['as_of']}。"
                f"60日平均绝对相关{corr_text}。"
            ),
        },
        "surprise": {
            "model_version": SURPRISE_VERSION,
            "as_of": surprise["trade_date"],
            "surprise_sum": surprise["surprise_sum"],
            "surprise_text": _fmt(surprise["surprise_sum"], 6),
            "n_used": int(surprise["n_used"]),
            "available_at": surprise["available_at"],
            "sentence": (
                f"公布意外合计为{_fmt(surprise['surprise_sum'], 6)}，使用{int(surprise['n_used'])}条，"
                f"截至{surprise['trade_date']}。国家编码保持原值。"
            ),
        },
        "liquidity": {
            "model_version": LIQ_VERSION,
            "as_of": liquid["trade_date"],
            "zscore": liquid["zscore"],
            "zscore_text": _fmt(liquid["zscore"], 6),
            "label": liquid["label"],
            "available_at": liquid["available_at"],
            "sentence": (
                f"期货成交额60日标准化为{_fmt(liquid['zscore'], 6)}，截至{liquid['trade_date']}，"
                f"状态为{liquid['label']}。"
            ),
        },
        "inputs": inputs,
        "excluded": excluded,
    }


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "all"
    if cmd == "all":
        run()
        report = verify()
    elif cmd == "verify":
        report = verify()
    else:
        raise SystemExit("用法: python -m gyzq_model all|verify")
    print("REPORT " + json.dumps(report, ensure_ascii=False, default=str), flush=True)
    if not report.get("ok"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
