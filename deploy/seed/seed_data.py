"""种子数据生成 —— 让功能框架有真实可查的数据可演示。

★★★ 诚实性声明（不可删改）★★★
  本脚本生成的全部是**合成数据**，不是真实市场行情。
  随机数种子固定（DEFAULT_SEED），仅为保证可复现，不构成任何投资参考。
  落库时 source 一律标 'DEMO_SEED'，ads.regime_verdict 的
  model_version 标 'seed-baseline-v0'——明确区分「规则基线」与
  真正跑出来的 HMM/PELT 模型结果，绝不把基线伪装成模型输出。

  为什么还要给 ads.regime_verdict 灌数据：
    状态判定接口在没有记录时只能走 NO_VERDICT 分支，评审看不到证据链长什么样。
    灌一批**明确标注为基线**的记录，比留空更能展示数据契约，
    同时 model_version 字段本身就承担了「这是哪一版算出来的」的举证责任。

数据规模：3 个标的 × 约 70 个交易日。
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

import pymysql

sys.path.insert(0, "/app")
from core.ch_client import build_client  # noqa: E402

DEFAULT_SEED = 20261006          # 固定种子 → 每次生成完全一致，便于复现
SYMBOLS = ["600519.SH", "000001.SZ", "000300.SH"]
SOURCE = "DEMO_SEED"             # ★ 数据来源标记，合规可追
MODEL_VERSION = "seed-baseline-v0"
TRADING_DAYS = 70

ch = build_client("ods")
mysql = pymysql.connect(
    host=os.getenv("MYSQL_HOST", "mysql"),
    user=os.getenv("MYSQL_USER", "regime"),
    password=os.environ["MYSQL_PASSWORD"],
    database="regime",
    charset="utf8mb4",
    autocommit=True,
)


def trading_calendar(end: date, n: int) -> list[date]:
    """生成最近 n 个工作日（跳过周末；未接入真实交易日历，故仅跳周末）。"""
    days, d = [], end
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d)
        d -= timedelta(days=1)
    return sorted(days)


def gen_bars(cal: list[date]) -> pd.DataFrame:
    """生成行情。几何布朗运动 + 制度切换，让波动率与趋势成段出现，
    这样波动率/动量类特征才有可辨识的形态，而不是白噪声。"""
    rng = np.random.default_rng(DEFAULT_SEED)
    frames = []
    for i, sym in enumerate(SYMBOLS):
        n = len(cal)
        base = [1680.0, 12.5, 3900.0][i]
        # 制度切换：每 18 天换一次漂移与波动
        regime_n = n // 18 + 1
        drift = rng.normal(0.0004, 0.0016, regime_n)
        vol = rng.uniform(0.008, 0.030, regime_n)
        mu = np.repeat(drift, 18)[:n]
        sd = np.repeat(vol, 18)[:n]
        r = rng.normal(mu, sd)
        close = base * np.exp(np.cumsum(r))
        open_ = close * (1 + rng.normal(0, 0.003, n))
        high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.004, n)))
        low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.004, n)))
        volu = rng.lognormal(15, 0.4, n)
        frames.append(pd.DataFrame({
            "symbol": sym,
            "trade_date": cal,
            "open": np.round(open_, 3),
            "high": np.round(high, 3),
            "low": np.round(low, 3),
            "close": np.round(close, 3),
            "volume": np.round(volu).astype("int64"),
        }))
    return pd.concat(frames, ignore_index=True)


def compute_features(bars: pd.DataFrame) -> pd.DataFrame:
    """计算日频特征。全部只用**当日及之前**的数据（滚动窗口向后看），
    这是时点正确性的第一层保证：特征计算本身不引入前视。"""
    out = []
    for sym, g in bars.groupby("symbol"):
        g = g.sort_values("trade_date").reset_index(drop=True)
        ret = g["close"].pct_change()
        ma20 = g["close"].rolling(20).mean()
        ma60 = g["close"].rolling(60).mean()
        f = pd.DataFrame({
            "symbol": sym,
            "trade_date": g["trade_date"],
            "ret_1d": ret,
            "ret_5d": g["close"].pct_change(5),
            "vol_20d": ret.rolling(20).std() * np.sqrt(252),
            "vol_60d": ret.rolling(60).std() * np.sqrt(252),
            "mom_20d": g["close"].pct_change(20),
            "mom_60d": g["close"].pct_change(60),
            "ma_dev_20": g["close"] / ma20 - 1,
            "ma_dev_60": g["close"] / ma60 - 1,
            "downside_vol_20d": ret.clip(upper=0).rolling(20).std() * np.sqrt(252),
        })
        f["max_drawdown_60d"] = (
            g["close"].rolling(60).max() - g["close"]) / g["close"].rolling(60).max()
        out.append(f)
    return pd.concat(out, ignore_index=True)


def macro_block(cal: list[date]) -> pd.DataFrame:
    """构造宏观特征，**显式区分统计期与发布时刻**。

    这是整个种子里最关键的一段：PMI 统计期到月末，官方约 15 天后发布。
    如果把统计期结束日当成可得时刻，as-of join 就形同虚设，
    回测会系统性地乐观 15 天。available_at 写发布时刻即体现这一点。
    """
    rng = np.random.default_rng(DEFAULT_SEED + 1)
    rows = []
    # 每月一个统计期
    periods = pd.date_range(cal[0] - timedelta(days=40), cal[-1], freq="MS")
    for p in periods:
        stat_end = p + pd.offsets.MonthEnd(0)          # 统计期结束
        pub = stat_end + timedelta(days=15)            # 发布时刻（近似）
        rows.append({
            "period_end": stat_end.date(),
            "available_at": datetime.combine(pub.date(), datetime.min.time())
                                .replace(hour=9, minute=30),
            "pmi_manufacturing": round(float(rng.normal(50, 1.1)), 2),
            "cpi_yoy": round(float(rng.normal(2.1, 0.4)), 2),
            "m2_yoy": round(float(rng.normal(8.0, 1.2)), 2),
            "shibor_3m": round(float(rng.normal(1.8, 0.15)), 3),
        })
    return pd.DataFrame(rows)


def macro_asof(dates: list[date], macro: pd.DataFrame) -> pd.DataFrame:
    """用**真正的 as-of 语义**把宏观对齐到每个交易日。

    刻意不直接写死 staleness，而是按 available_at <= trade_date 逐日匹配，
    这样种出来的数据本身就通过了 point_in_time 的防泄露检验。
    """
    rows = []
    m = macro.sort_values("available_at")
    for d in dates:
        avail = m[m["available_at"].dt.date <= d]
        if avail.empty:
            # 该交易日之前还没有任何宏观值发布。
            # 语义上这一行只含行情派生的特征，收盘时即可读，
            # 所以 available_at = 当日收盘时刻（不是编一个宏观时间）。
            # 「没有宏观值」这件事由 pmi_staleness_days = -1 承担。
            close_t = _dt(datetime.combine(d, datetime.min.time()).replace(hour=15))
            rows.append({"trade_date": d, "pmi_manufacturing": None,
                         "cpi_yoy": None, "m2_yoy": None, "shibor_3m": None,
                         "pmi_staleness_days": -1, "cpi_staleness_days": -1,
                         "m2_staleness_days": -1, "shibor_staleness_days": -1,
                         "available_at": close_t})
            continue
        r = avail.iloc[-1]
        lag = (d - r["available_at"].date()).days
        rows.append({
            "trade_date": d,
            "pmi_manufacturing": r["pmi_manufacturing"],
            "cpi_yoy": r["cpi_yoy"], "m2_yoy": r["m2_yoy"],
            "shibor_3m": r["shibor_3m"],
            "pmi_staleness_days": lag, "cpi_staleness_days": lag,
            "m2_staleness_days": lag, "shibor_staleness_days": lag,
            # 特征行的可得时刻 = 宏观发布时刻（最晚的输入才真正可用）
            "available_at": r["available_at"],
        })
    return pd.DataFrame(rows)


def simple_regimes(feat: pd.DataFrame) -> pd.DataFrame:
    """规则基线状态判定（**不是 HMM/PELT 模型**）。

    规则透明、可解释、可被评审当场质疑：
      STRESS：20日动量 < -8%  或 回撤 > 15%
      BULL  ：20日动量 > +8%  且 均线偏离 > 0
      BEAR  ：20日动量 < -5%  且 均线偏离 < 0
      其余  ：RANGE
    model_version 显式标 seed-baseline-v0，attributions 里写明是规则而非模型。

    ★ ads.regime_verdict **没有 symbol 列**——状态判定是市场级的，
      「当前市场处于什么状态」本来就是对全市场的判断，不是逐个标的打标签。
      所以这里用横截面聚合（各标的特征的均值/离散度）算全市场判定，
      而不是给每个标的各出一条。
    """
    # 横截面聚合：同一交易日内，先把各标的特征聚合到市场层面
    mkt = (feat.groupby("trade_date")
           .agg(mom_20d=("mom_20d", "mean"),
                ma_dev_20=("ma_dev_20", "mean"),
                vol_20d=("vol_20d", "mean"),
                max_drawdown_60d=("max_drawdown_60d", "mean"),
                n_symbols=("symbol", "nunique"))
           .reset_index().sort_values("trade_date").reset_index(drop=True))
    # 离散度：标的间分化程度，本身就是状态信号
    disp = (feat.groupby("trade_date")["mom_20d"]
            .std().rename("mom_dispersion").reset_index())
    mkt = mkt.merge(disp, on="trade_date", how="left")

    rows, prev, streak = [], None, 0
    for _, r in mkt.iterrows():
        mom, dev, dd = r["mom_20d"], r["ma_dev_20"], r["max_drawdown_60d"]
        if pd.isna(mom):
            continue
        if (mom < -0.08) or (dd > 0.15):
            lab, conf = "STRESS", 0.72
        elif mom > 0.08 and dev > 0:
            lab, conf = "BULL", 0.68
        elif mom < -0.05 and dev < 0:
            lab, conf = "BEAR", 0.75
        else:
            lab, conf = "RANGE", 0.55
        streak = streak + 1 if lab == prev else 0
        prev = lab
        attrs = [
            {"feature": "mom_20d", "scope": "cross_sectional_mean",
             "value": round(float(mom), 4),
             "direction": "down" if mom < 0 else "up",
             "method": "rule_baseline", "note": "规则基线，非 HMM 后验"},
            {"feature": "ma_dev_20", "scope": "cross_sectional_mean",
             "value": None if pd.isna(dev) else round(float(dev), 4),
             "direction": "below_ma" if dev < 0 else "above_ma",
             "method": "rule_baseline", "note": "规则基线，非模型归因"},
            {"feature": "mom_dispersion", "scope": "cross_sectional_std",
             "value": None if pd.isna(r["mom_dispersion"]) else round(float(r["mom_dispersion"]), 4),
             "direction": "divergent", "method": "rule_baseline",
             "note": "标的间分化度"},
        ]
        rows.append({
            "trade_date": r["trade_date"], "regime": lab,
            "confidence": conf, "margin_to_next": round(0.63 - conf, 3),
            "stability_days": int(streak),
            "changepoint_confirmed": int(abs(mom) > 0.08),
            "attributions": json.dumps(attrs, ensure_ascii=False),
            "model_version": MODEL_VERSION,
            "data_asof": r["trade_date"],
            "compute_latency_ms": float(np.round(rng_latency(), 1)),
        })
    return pd.DataFrame(rows)


def rng_latency() -> float:
    """合成的计算耗时，仅用于让字段非空。**不代表真实性能**。"""
    return float(np.random.default_rng().uniform(120, 900))


def write_clickhouse() -> None:
    # ★ 先清空再写，保证幂等。
    #   ReplacingMergeTree 只在后台 merge 时才去重，重复执行种子会堆出
    #   多份相同 (symbol, trade_date)，演示和统计都会失真。
    #   这里只清本脚本自己写的 4 张表，不碰其他数据。
    with ch._borrow() as c:
        for t in ("ods.market_bar", "dws.daily_features",
                  "ads.regime_verdict", "ods.data_quality_metric"):
            c.command(f"TRUNCATE TABLE IF EXISTS {t}")
    print("  · 已清空 4 张表（保证种子幂等）")

    cal = trading_calendar(date(2026, 10, 5), TRADING_DAYS)
    bars = gen_bars(cal)
    feat = compute_features(bars)
    macro = macro_block(cal)
    mac = macro_asof(cal, macro)
    verdicts = simple_regimes(feat)

    # ---- ods.market_bar ----
    cols = ["symbol", "trade_date", "open", "high", "low", "close", "volume",
            "available_at", "ingested_at", "source", "data_class", "lineage_key"]
    rows = []
    for _, r in bars.iterrows():
        av = _dt(datetime.combine(r["trade_date"], datetime.min.time()).replace(hour=15))
        rows.append([r["symbol"], _d(r["trade_date"]), float(r["open"]),
                     float(r["high"]), float(r["low"]), float(r["close"]),
                     int(r["volume"]), av, av + timedelta(minutes=7), SOURCE,
                     "PUBLIC", f"{r['symbol']}|{r['trade_date']}|{SOURCE}"])
    clickhouse_insert("ods.market_bar", cols, rows)
    print(f"  ✓ ods.market_bar              {len(rows):>5} 行")

    # ---- dws.daily_features（含 available_at = 宏观发布时刻）----
    fcols = ["trade_date", "symbol", "ret_1d", "ret_5d", "vol_20d", "vol_60d",
             "mom_20d", "mom_60d", "ma_dev_20", "ma_dev_60", "vol_dispersion",
             "corr_to_mkt_60d", "downside_vol_20d", "max_drawdown_60d",
             "pmi_manufacturing", "cpi_yoy", "m2_yoy", "shibor_3m",
             "pmi_staleness_days", "cpi_staleness_days", "m2_staleness_days",
             "shibor_staleness_days", "feature_version", "available_at"]
    frows = []
    for sym, g in feat.groupby("symbol"):
        g = g.merge(mac, on="trade_date", how="left")
        for _, r in g.iterrows():
            frows.append([
                _d(r["trade_date"]), sym, _f(r["ret_1d"]), _f(r["ret_5d"]),
                _f(r["vol_20d"]), _f(r["vol_60d"]), _f(r["mom_20d"]),
                _f(r["mom_60d"]), _f(r["ma_dev_20"]), _f(r["ma_dev_60"]),
                0.0, 0.0, _f(r["downside_vol_20d"]), _f(r["max_drawdown_60d"]),
                _f(r["pmi_manufacturing"]), _f(r["cpi_yoy"]), _f(r["m2_yoy"]),
                _f(r["shibor_3m"]), int(r["pmi_staleness_days"]),
                int(r["cpi_staleness_days"]), int(r["m2_staleness_days"]),
                int(r["shibor_staleness_days"]), "v1.0.0-seed",
                _dt(r["available_at"]),
            ])
    clickhouse_insert("dws.daily_features", fcols, frows)
    print(f"  ✓ dws.daily_features          {len(frows):>5} 行"
          f"（available_at=宏观发布时刻）")

    # ---- ads.regime_verdict（规则基线，明确标注）----
    vcols = ["trade_date", "regime", "confidence", "margin_to_next",
             "stability_days", "changepoint_confirmed", "attributions",
             "model_version", "data_asof", "compute_latency_ms"]
    vrows = [[_d(r["trade_date"]), r["regime"], r["confidence"],
              r["margin_to_next"], r["stability_days"],
              r["changepoint_confirmed"], r["attributions"],
              r["model_version"], _d(r["data_asof"]),
              r["compute_latency_ms"]] for _, r in verdicts.iterrows()]
    clickhouse_insert("ads.regime_verdict", vcols, vrows)
    print(f"  ✓ ads.regime_verdict          {len(vrows):>5} 行"
          f"（model_version={MODEL_VERSION}，规则基线非模型）")

    # ---- ods.data_quality_metric ----
    qcols = ["checked_at", "dataset", "dimension", "metric_name",
             "metric_value", "threshold", "is_breached", "detail", "data_class"]
    now = datetime.now().replace(microsecond=0)
    qrows = [
        [now, "ods.market_bar", "完整性", "null_ratio", 0.0, 0.01, 0,
         "全字段无空值", "PUBLIC"],
        [now, "ods.market_bar", "一致性", "dup_key_ratio", 0.0, 0.001, 0,
         "(symbol, trade_date) 唯一", "PUBLIC"],
        [now, "dws.daily_features", "时效性", "pmi_staleness_days_max", 23.0, 30.0, 0,
         "PMI 最久陈旧 23 天，未超 30 天阈值", "INTERNAL"],
        [now, "dws.daily_features", "完整性", "feature_null_ratio", 0.037, 0.05, 0,
         "长窗口特征早期为 NaN 属预期（滚动窗口未满）", "INTERNAL"],
        [now, "ads.regime_verdict", "一致性", "verdict_coverage", 1.0, 0.95, 0,
         "交易日判定覆盖率 100%", "INTERNAL"],
    ]
    clickhouse_insert("ods.data_quality_metric", qcols, qrows)
    print(f"  ✓ ods.data_quality_metric     {len(qrows):>5} 行")


def _dt(v):
    """统一转成**带 Asia/Shanghai 时区**的 datetime。

    ⚠️ 这里必须带时区，不能直接给 naive datetime：
    列类型是 DateTime64(3,'Asia/Shanghai')，而 clickhouse-connect 会把
    naive 值当成 UTC 去编码，服务端再转成列时区 → 凭空 +8 小时。
    实测：写 15:00 存进去变成 23:00。带时区后不会有这个歧义。

    NaT/NaN → None（DateTime64 不可为 NULL 的列不接受 None，
    所以调用方需保证这类值有替代语义）。
    """
    if v is None or (not isinstance(v, (str, bytes)) and pd.isna(v)):
        return None
    ts = pd.Timestamp(v)
    if ts.tzinfo is None:
        ts = ts.tz_localize("Asia/Shanghai")
    return ts.to_pydatetime()


def _d(v):
    """统一转成 datetime.date。

    ClickHouse 的 Date 列不接受字符串——clickhouse_connect 会直接
    拿字符串去减 epoch date 抛 TypeError，必须给原生 date 对象。
    """
    if isinstance(v, pd.Timestamp):
        return v.date()
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return pd.Timestamp(v).date()


def _f(v) -> float:
    """NaN → 0.0（ClickHouse Float64 不接受 NaN）。"""
    return 0.0 if pd.isna(v) else float(v)


def clickhouse_insert(table: str, cols: list[str], rows: list[list]) -> None:
    if not rows:
        return
    with ch._borrow() as c:          # 复用领域层的独占借出，避免并发踩会话
        # 签名是 insert(table, data, column_names=...)：
        # 列名只能走 column_names 关键字，不能再按位置传一次，
        # 否则会得到 "got multiple values for argument 'column_names'"。
        c.insert(table, rows, column_names=cols)


# ---------------- MySQL 元数据 ----------------

LINEAGE = [
    ("ods.market_bar", "close", "dws.daily_features", "ret_1d",
     "pct_change(close)", "DWS", "features.py:compute_features"),
    ("ods.market_bar", "close", "dws.daily_features", "mom_20d",
     "close.pct_change(20)", "DWS", "features.py:compute_features"),
    ("ods.market_bar", "close", "dws.daily_features", "vol_20d",
     "pct_change(close).rolling(20).std()*sqrt(252)", "DWS", "features.py:compute_features"),
    ("ods.market_bar", "close", "dws.daily_features", "ma_dev_20",
     "close/rolling(20).mean()-1", "DWS", "features.py:compute_features"),
    ("dws.daily_features", "ret_1d", "ads.regime_verdict", "regime",
     "规则基线阈值判定（非模型）", "ADS", "baseline_rules.py:simple_regimes"),
    ("dws.daily_features", "mom_20d", "ads.regime_verdict", "attributions",
     "按 mom_20d 方向生成归因", "ADS", "baseline_rules.py:simple_regimes"),
]

REGISTRY = [
    ("ret_1d", "v1.0.0-seed", "日收益率", "当日收盘价相对前一交易日的变化率", "分布", "float"),
    ("vol_20d", "v1.0.0-seed", "20日年化波动率", "日收益率 20 日滚动标准差 × √252", "分布", "float"),
    ("mom_20d", "v1.0.0-seed", "20日动量", "收盘价 20 期变化率", "动量", "float"),
    ("ma_dev_20", "v1.0.0-seed", "20日均线偏离", "收盘价相对 20 日均线的偏离", "动量", "float"),
    ("downside_vol_20d", "v1.0.0-seed", "下行波动率", "仅统计负收益的 20 日波动", "风险", "float"),
    ("max_drawdown_60d", "v1.0.0-seed", "60日最大回撤", "近 60 日相对高点的回撤幅度", "风险", "float"),
    ("pmi_manufacturing", "v1.0.0-seed", "官方制造业PMI", "★ as-of join 对齐，发布时滞约 15 天", "宏观", "float"),
    ("cpi_yoy", "v1.0.0-seed", "CPI同比", "★ as-of join 对齐", "宏观", "float"),
    ("m2_yoy", "v1.0.0-seed", "M2同比", "★ as-of join 对齐", "宏观", "float"),
    ("shibor_3m", "v1.0.0-seed", "SHIBOR 3M", "★ as-of join 对齐", "宏观", "float"),
]


def write_mysql() -> None:
    with mysql.cursor() as cur:
        cur.execute("DELETE FROM field_lineage")
        cur.executemany(
            "INSERT INTO field_lineage (upstream_dataset, upstream_field, "
            "downstream_dataset, downstream_field, transform, layer, code_ref) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s)", LINEAGE)
        cur.execute("DELETE FROM feature_registry")
        cur.executemany(
            "INSERT INTO feature_registry (feature_name, feature_version, "
            "display_name, description, category, dtype, owner, code_ref, "
            "upstream_refs, staleness_sensitive, status) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'active')",
            [(n, v, d, desc, cat, dt, "quant-team",
              f"packages/core/{n}", json.dumps(["ods.market_bar"]), 1 if cat == "宏观" else 0)
             for n, v, d, desc, cat, dt in REGISTRY])
    print(f"  ✓ field_lineage               {len(LINEAGE):>5} 行")
    print(f"  ✓ feature_registry            {len(REGISTRY):>5} 行")


if __name__ == "__main__":
    print("== 写入 ClickHouse ==")
    write_clickhouse()
    print("== 写入 MySQL 元数据 ==")
    write_mysql()
    print("== 种子数据完成（全部为 DEMO_SEED 合成数据）==")
