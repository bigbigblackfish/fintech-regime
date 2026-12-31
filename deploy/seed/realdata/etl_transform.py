"""真实数据 ETL —— 变换层（纯 pandas，不连数据库）

输入：deploy/seed/realdata/raw/ 下的 MCP 采集产物
输出：deploy/seed/realdata/stage/ 下的 TSV，供 load_real_data.sh 灌库

★★★ 诚信声明 ★★★
本脚本不做任何数值插值、不填补缺失、不合成序列。
所有行情值直接来自 Gangtise MCP；宏观值直接来自聚源 MCP。
唯一的「推导」是我们自己定义的口径列：
  - available_at：日线固定为当日 15:00（A股收盘），这是口径约定不是源数据
  - 宏观 available_at：发布日 09:30，release_date_source 列如实标注来源可信度
这两列的推导依据都写在 docs/02-数据需求清单.md §2 里。

为什么分两段（transform → load）：
  本机 16GB 内存 + 12 个容器已在运行，ClickHouse 容器是低内存 profile。
  变换在本机 venv 跑、灌库用流式 stdin，避免把 12 万行同时压进两端内存。
"""
from __future__ import annotations

import glob
import json
import os
import re
import sys
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "raw")
STAGE = os.path.join(HERE, "stage")
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..", "..", "packages")))
from core.adapters import bar_ods_row, crossasset_row_to_bar, quote_row_to_bar  # noqa: E402
from instrument_meta import INDUSTRY, load_index_meta, index_industry_fields  # noqa: E402
from sentiment import score_one  # noqa: E402

os.makedirs(STAGE, exist_ok=True)
#A股收盘时刻：日线「真实可得」的最早时点
CLOSE_TS = "15:00:00"
MACRO_PUBLISH_TS = "09:30:00"


def log(msg: str) -> None:
    """stdout 供 pipeline 进度条；logging 供容器运维检索。"""
    import logging

    print(f"[etl] {msg}", flush=True)
    logging.getLogger("etl").info("%s", msg)


# ============================================================
# 1. 行情标准化
# ============================================================
def load_bars() -> pd.DataFrame:
    frames = []
    for f in sorted(glob.glob(os.path.join(RAW, "quotes", "*.csv"))):
        d = pd.read_csv(f)
        qfq = "开盘价(前复权)" in d.columns
        # ★ 坑：DataFrame.rename(dict) 位置传参作用在**索引**上，改列名必须写
        #   columns=。写成 d.rename({...}) 会静默不生效，且不报错。
        if qfq:
            d = d.rename(columns={c + "(前复权)": c
                                  for c in ["开盘价", "最高价", "最低价", "收盘价",
                                            "收盘价/最新价", "昨收价", "涨跌额", "涨跌幅"]})
        if "收盘价/最新价" in d.columns and "收盘价" not in d.columns:
            d = d.rename(columns={"收盘价/最新价": "收盘价"})
        keep = ["security_abbr", "security_code", "date", "开盘价", "最高价",
                "最低价", "收盘价", "昨收价", "涨跌额", "涨跌幅", "成交量", "成交额"]
        if "source" in d.columns:
            keep.append("source")
        d = d[keep].copy()
        d["adj_mode"] = "qfq" if qfq else "raw"
        frames.append(d)
    if not frames:
        raise SystemExit("quotes 目录为空：先跑采集脚本")

    df = pd.concat(frames, ignore_index=True)
    df["date"] = pd.to_datetime(df["date"])
    df = df.rename(columns={
        "security_code": "symbol",
        "security_abbr": "name",
        "开盘价": "open", "最高价": "high", "最低价": "low", "收盘价": "close",
        "昨收价": "prev_close", "涨跌额": "chg", "涨跌幅": "pct_chg",
        "成交量": "volume", "成交额": "amount",
    })
    # 指数与个股分离：文档 §2.6 第 4 条记录过「000300.SH 被当个股灌入」的错
    index_meta = load_index_meta()
    if "source" in df.columns:
        df["fetch_source"] = df["source"].fillna("").astype(str).replace({"": "GANGTISE"})
    else:
        df["fetch_source"] = "GANGTISE"
    df["asset_type"] = np.where(df["symbol"].isin(index_meta.keys()), "INDEX", "EQUITY")
    df = df.sort_values(["symbol", "date"]).reset_index(drop=True)
    dup = int(df.duplicated(["symbol", "date"]).sum())
    log(f"bars loaded: {len(df)} rows / {df.symbol.nunique()} symbols / "
        f"{df.date.min().date()}~{df.date.max().date()} / dup={dup}")
    if dup:
        raise SystemExit(f"存在 {dup} 条重复 (symbol,date)，拒绝入库——先查采集逻辑")
    return df


# ============================================================
# 2. 质量位图 + 质量指标
#    bit0=缺价 bit1=价格越界 bit2=非正价 bit3=零成交
#    与 01_tables.sql 的注释保持一致（2026-11-22 修正）
# ============================================================
def quality_flags(df: pd.DataFrame) -> pd.DataFrame:
    px = ["open", "high", "low", "close"]
    miss = df[px].isna().any(axis=1).astype(np.uint8)
    oob = ((df["high"] < df[["open", "close", "low"]].max(axis=1) - 1e-6) |
           (df["low"] > df[["open", "close", "high"]].min(axis=1) + 1e-6)).astype(np.uint8)
    nonpos = (df[px].le(0).any(axis=1)).astype(np.uint8)
    zerovol = (df["volume"].fillna(0) <= 0).astype(np.uint8)
    # pandas 2.x 的 Series 不支持 `<< int`，位图用乘 2 的幂等价实现
    df["quality_flags"] = (miss + oob * 2 + nonpos * 4 + zerovol * 8).astype(np.uint8)
    log(f"quality: missing_price={int(miss.sum())} oob={int(oob.sum())} "
        f"nonpos={int(nonpos.sum())} zero_vol={int(zerovol.sum())}")
    return df


# ============================================================
# 3. 交易日历（自上证指数实际成交日反推）
# ============================================================
def build_calendar(bars: pd.DataFrame) -> pd.DataFrame:
    idx = bars[bars.symbol == "000001.SH"]
    if idx.empty:
        raise SystemExit("缺少 000001.SH 指数日线，无法反推交易日历")
    tdays = pd.DatetimeIndex(sorted(idx["date"].unique()))
    cal = pd.DataFrame({"cal_date": pd.date_range(tdays.min(), tdays.max(), freq="D")})
    cal["is_trading_day"] = cal["cal_date"].isin(tdays).astype(int)
    cal["trading_day_index"] = np.where(
        cal["is_trading_day"] == 1,
        cal["cal_date"].map({d: i for i, d in enumerate(tdays)}), np.nan)
    td = pd.Series(tdays)
    nxt = td.shift(-1)
    # prev/next 交易日用 as-of 匹配，而不是 dict(zip(...)) + ffill/bfill：
    # NaT 作字典键永远匹配不上（NaT != NaT），首行会得到无效值，
    # MySQL 侧直接报 "Incorrect date value: '0'"。
    # 语义：strictly-before 的最近交易日 / strictly-after 的最早交易日，
    # 非交易日同样适用；窗口两端无解时保留 NULL。
    ref = pd.DataFrame({"td": pd.DatetimeIndex(tdays)}).sort_values("td")
    base = cal[["cal_date"]].sort_values("cal_date")
    cal["prev_trading_day"] = pd.merge_asof(
        base, ref.rename(columns={"td": "prev_trading_day"}),
        left_on="cal_date", right_on="prev_trading_day",
        direction="backward", allow_exact_matches=False
    )["prev_trading_day"].values
    cal["next_trading_day"] = pd.merge_asof(
        base, ref.rename(columns={"td": "next_trading_day"}).sort_values("next_trading_day"),
        left_on="cal_date", right_on="next_trading_day",
        direction="forward", allow_exact_matches=False
    )["next_trading_day"].values
    cal["ym"] = cal["cal_date"].dt.strftime("%Y%m")
    cal["day_of_week"] = cal["cal_date"].dt.dayofweek + 1
    cal["is_source_derived"] = 1
    cal["holiday_name"] = ""
    cal["cal_date"] = cal["cal_date"].dt.strftime("%Y-%m-%d")
    for c in ("prev_trading_day", "next_trading_day"):
        # NaT -> 字面量 \N，由 gen_mysql_sql.py 转成 SQL NULL
        cal[c] = pd.to_datetime(cal[c]).dt.strftime("%Y-%m-%d").fillna(r"\N")
    cal["trading_day_index"] = cal["trading_day_index"].fillna(-1).astype(int)
    log(f"calendar: {len(cal)} days / {int(cal.is_trading_day.sum())} trading days / "
        f"{int((cal.is_trading_day == 0).sum())} non-trading / "
        f"prev_null={int((cal.prev_trading_day == chr(92) + 'N').sum())}")
    return cal


# ============================================================
# 4. 标的维表
# ============================================================
def build_instruments(bars: pd.DataFrame, hs300: set[str]) -> pd.DataFrame:
    meta = (bars[["symbol", "name", "asset_type"]].drop_duplicates("symbol")
            .reset_index(drop=True))
    def board(sym: str) -> str:
        if sym.endswith(".SH"):
            c = sym.split(".")[0]
            return "科创板" if c.startswith("688") else "主板"
        c = sym.split(".")[0]
        if c.startswith(("300", "301", "302")):
            return "创业板"
        return "主板" if c.startswith(("000", "001", "002", "003")) else "主板"
    meta["sec_code"] = meta["symbol"].str.split(".").str[0]
    meta["exchange"] = meta["symbol"].str.split(".").str[1]
    meta["board"] = np.where(meta["asset_type"] == "INDEX", "", meta["symbol"].map(board))
    meta["in_hs300"] = meta["symbol"].isin(hs300).astype(int)
    index_meta = load_index_meta()

    def _sw_fields(sym: str) -> tuple[str, str, str, str]:
        if sym in INDUSTRY:
            return INDUSTRY[sym]
        if sym in index_meta:
            return index_industry_fields(sym)
        return ("", "", "", "")

    for col, idx in (("sw_l1_code", 0), ("sw_l1_name", 1),
                     ("sw_l2_name", 2), ("sw_l3_name", 3)):
        meta[col] = meta["symbol"].map(lambda s: _sw_fields(s)[idx])
    meta.loc[meta.asset_type == "INDEX", "name"] = meta.loc[
        meta.asset_type == "INDEX", "symbol"].map(index_meta).fillna(meta["name"])
    meta["data_class"] = "PUBLIC"
    log(f"instruments: {len(meta)} rows / equities={int((meta.asset_type=='EQUITY').sum())} "
        f"/ indices={int((meta.asset_type=='INDEX').sum())}")
    return meta


# ============================================================
# 5. 横截面宽度（状态识别的直接输入）
# ============================================================
def build_breadth(bars: pd.DataFrame) -> pd.DataFrame:
    eq = bars[bars.asset_type == "EQUITY"].copy()
    eq = eq.sort_values(["symbol", "date"])
    g = eq.groupby("symbol", group_keys=False)
    eq["ret_1d"] = g["close"].pct_change() * 100.0
    eq["ma20"] = g["close"].transform(lambda s: s.rolling(20, min_periods=20).mean())
    eq["ma60"] = g["close"].transform(lambda s: s.rolling(60, min_periods=60).mean())

    rows = []
    for d, sub in eq.groupby("date", sort=True):
        s = sub.dropna(subset=["ret_1d"])
        if len(s) < 20:
            continue
        chg = s["ret_1d"]
        rows.append({
            "trade_date": d,
            "n_equities": len(s),
            "n_advancers": int((chg > 0).sum()),
            "n_decliners": int((chg < 0).sum()),
            "n_unchanged": int((chg == 0).sum()),
            "n_limit_up": int((chg >= 9.8).sum()),
            "n_limit_down": int((chg <= -9.8).sum()),
            "pct_above_ma20": float((s.close > s.ma20).mean() * 100),
            "pct_above_ma60": float((s.close > s.ma60).mean() * 100),
            "median_ret_1d": float(chg.median()),
            "mean_ret_1d": float(chg.mean()),
            "cross_sec_vol": float(chg.std()),
            "amount_total": float(sub["amount"].sum()),
        })
    b = pd.DataFrame(rows)
    log(f"breadth: {len(b)} trading days / {b.trade_date.min().date()}~{b.trade_date.max().date()}")
    return b


# ============================================================
# 6. 特征宽表 + 宏观 as-of join（时点正确性主战场）
# ============================================================
def load_macro() -> pd.DataFrame | None:
    p = os.path.join(RAW, "macro_indicators.csv")
    if not os.path.exists(p):
        log("macro_indicators.csv 不存在——宏观列将留空（不伪造）")
        return None
    m = pd.read_csv(p)
    m["period_end"] = pd.to_datetime(m["period_end"])
    m["release_date"] = pd.to_datetime(m["release_date"])
    m["available_at"] = m["release_date"] + pd.Timedelta(
        hours=int(MACRO_PUBLISH_TS[:2]), minutes=int(MACRO_PUBLISH_TS[3:5]))
    log(f"macro: {len(m)} rows / {m.indicator_code.nunique()} indicators / "
        f"{m.period_end.min().date()}~{m.period_end.max().date()}")
    return m


# 指标名 → 特征列名的映射。
# ★ 两条硬约束：
#   1) 顺序敏感——next() 取第一个命中的 key。「非制造业采购经理指数」是
#      「制造业采购经理指数」的子串，制造业在前会抢走非制造业的列。
#   2) 必须能区分同名不同口径的序列——CPI 有「上年同月=100 同比」和
#      「上月=100 环比」两条，社融有「存量同比」和「增量当期值」两条，
#      若都映射到同一列，concat 会产生重名列，eq[col] 变成 DataFrame。
MACRO_COLUMN_MAP = {
    "上月=100": "cpi_mom",
    "社会融资规模增量": "afre_flow",
    "社会融资规模存量": "afre_stock_yoy",
    "非制造业": "pmi_nonmanuf",
    "制造业采购经理指数": "pmi_manufacturing",
    "制造业PMI": "pmi_manufacturing",
    # ★ PPI 必须排在「上年同月=100」之前：PPI 全称
    #   「工业生产者出厂价格指数(PPI):上年同月=100:...」也含这个子串，
    #   若通用键在前，PPI 会抢占 cpi_yoy 列。
    "PPI": "ppi_yoy",
    "上年同月=100": "cpi_yoy",
    "CPI": "cpi_yoy",
    "M2": "m2_yoy",
    "M1": "m1_yoy",
    "社会融资规模": "afre_stock_yoy",
    "新增贷款": "new_rmb_loan",
    "GDP": "gdp_yoy",
    "SHIBOR": "shibor_3m",
    "国债到期收益率:10年": "bond_yield_10y",
    "工业增加值": "industrial_add_yoy",
    "社会消费品零售总额": "retail_sales_yoy",
}


def build_features(bars: pd.DataFrame, macro: pd.DataFrame | None,
                   breadth: pd.DataFrame | None = None) -> pd.DataFrame:
    from core.features import DAILY_FEATURE_ASSETS, compute_features

    src = bars[bars.asset_type.isin(DAILY_FEATURE_ASSETS)].copy()
    src = src.drop_duplicates(["symbol", "date"], keep="last")
    src = src.sort_values(["symbol", "date"])
    if src.empty:
        raise SystemExit("没有可计算特征的行情")
    feat_in = src.rename(columns={"date": "trade_date"})
    src_cols = [c for c in ("symbol", "trade_date", "high", "low", "close", "amount") if c in feat_in.columns]
    eq = compute_features(feat_in[src_cols]).rename(columns={"trade_date": "date"})
    eq["date"] = pd.to_datetime(eq["date"])
    log(f"features base: {len(eq)} rows / {eq.symbol.nunique()} symbols / "
        f"assets={sorted(src.asset_type.unique())}")

    # 与沪深 300 的 60 日相关。不满 60 个收益样本保持空值。
    mkt = (bars[(bars.symbol == "000300.SH")].sort_values("date")
            .set_index("date")["close"].pct_change().rename("mkt_ret"))
    eq = eq.merge(mkt, left_on="date", right_index=True, how="left")
    # 逐 symbol 计算滚动相关。不能直接对 groupby 用 rolling().corr()：
    # 返回值带 (symbol, date) 双层索引，drop 第一层后 date 在全表重复，
    # 回填时会抛 "cannot reindex on an axis with duplicate labels"。
    parts = []
    for _sym, sub in eq.groupby("symbol", sort=False):
        sub = sub.copy()
        sub["corr_to_mkt_60d"] = sub["ret_1d"].rolling(
            60, min_periods=60).corr(sub["mkt_ret"])
        parts.append(sub)
    eq = pd.concat(parts, ignore_index=True)
    eq = eq.drop(columns=["mkt_ret"])

    # ── 宏观 as-of join（backward，绝不向前取值）──
    macro_cols = ["pmi_manufacturing", "pmi_nonmanuf", "cpi_yoy", "cpi_mom", "ppi_yoy",
                  "m2_yoy", "m1_yoy", "afre_stock_yoy", "afre_flow", "new_rmb_loan",
                  "gdp_yoy", "shibor_3m", "bond_yield_10y", "industrial_add_yoy",
                  "retail_sales_yoy"]
    # ★ 这里**不能**预先建同名列：merge 遇到两侧同名列会静默加 _x/_y 后缀，
    #   结果原列永远是 NaN，宏观对齐全表落空（曾踩过）。正确做法是先 merge
    #   再补齐缺的列。
    if macro is not None and len(macro):
        left = pd.DataFrame({"date": sorted(eq["date"].unique())}).sort_values("date")
        # ★ 关键：as-of 的左键必须是**当日收盘时刻**，不是当日 00:00。
        #   若用 00:00 比较，「发布日当天 09:30 公布」的数据会被判为「尚未发布」，
        #   当天白白丢掉一次更新。实测 3 年窗口因此少用了 25 次宏观更新
        #   （每个发布日各一次）。方向是偏保守而非泄露，但仍与
        #   available_at=15:00 的口径约定不自洽，故改正。
        left["_asof_ts"] = left["date"] + pd.Timedelta(
            hours=int(CLOSE_TS[:2]), minutes=int(CLOSE_TS[3:5]))
        mapped = []
        seen_cols: set[str] = set()
        for code, sub in macro.groupby("indicator_code"):
            name = str(sub["indicator_name"].iloc[0])
            col = next((v for k, v in MACRO_COLUMN_MAP.items() if k in name), None)
            if col is None:
                log(f"  skip unmapped indicator {code}: {name[:40]}")
                continue
            if col in seen_cols:
                # 两个指标代码抢同一列——必须显式丢弃并告警，
                # 否则 concat 后出现重名列，下游 eq[col] 变 DataFrame
                log(f"  DUPLICATE column '{col}' from indicator {code} "
                    f"({name[:36]}) — skipped")
                continue
            seen_cols.add(col)
            mapped.append((col, sub.sort_values("available_at")[["available_at", "value", "period_end"]]))
        # 所有指标先各自算出 (date, col) 再一次性 merge。
        # 逐个 merge 会因列名已存在而被 pandas 加 _x/_y 后缀，
        # 结果 eq[col] 取不到（KeyError）。
        tdfs = []
        for col, sub in mapped:
            r = pd.merge_asof(
                left[["_asof_ts"]].rename(columns={"_asof_ts": "_ts"}),
                sub.rename(columns={"value": "_v", "period_end": "_p"}),
                left_on="_ts", right_on="available_at",
                direction="backward",      # ★ 只匹配已发布的值——前视偏差在此被结构阻断
                allow_exact_matches=True)
            t = pd.DataFrame({col: r["_v"].values}, index=left["date"])
            delta = (left["_asof_ts"].to_numpy() - r["available_at"].to_numpy()) / np.timedelta64(1, "D")
            stale = pd.Series(np.round(delta), index=left["date"])
            stale = stale.where(pd.notna(r["_v"].to_numpy()), -1).fillna(-1).astype(int)
            t[f"{col}_staleness_days"] = stale
            tdfs.append(t)
        if tdfs:
            # 以 date 为索引横向拼接（axis=1 concat 会把 date 列重复出来，
            # 再按 date merge 会报 "column label 'date' is not unique"）
            eq = eq.merge(pd.concat(tdfs, axis=1), left_on="date",
                          right_index=True, how="left")
        for col in macro_cols:
            if col not in eq.columns:            # 本批没采到的指标补空列，而不是留缺列
                eq[col] = np.nan
            if f"{col}_staleness_days" not in eq.columns:
                eq[f"{col}_staleness_days"] = -1
            hit = int(eq[col].notna().sum())
            log(f"  asof {col}: {hit}/{len(eq)} rows filled")

    # ── 横截面波动率离散度（市场级特征，按交易日广播到各标的）──
    eq["vol_dispersion"] = np.nan
    if breadth is not None and len(breadth):
        bmap = dict(zip(breadth["trade_date"], breadth["cross_sec_vol"]))
        eq["vol_dispersion"] = eq["date"].map(bmap)
        log(f"  vol_dispersion: {int(eq['vol_dispersion'].notna().sum())}/{len(eq)} rows filled")

    eq["feature_version"] = "real-feat-v1"
    eq["available_at"] = eq["date"] + pd.Timedelta(
        hours=int(CLOSE_TS[:2]), minutes=int(CLOSE_TS[3:5]))
    eq["computed_at"] = datetime.now()
    log(f"features: {len(eq)} rows")
    return eq


def feature_load_frame(feat: pd.DataFrame) -> pd.DataFrame:
    """宽表灌库列。窗口不足保持空值，不用 0 填充。"""
    fc = pd.DataFrame({
        "trade_date": pd.to_datetime(feat["date"]).dt.strftime("%Y-%m-%d"),
        "symbol": feat["symbol"],
    })
    for col in ["ret_1d", "ret_5d", "vol_20d", "vol_60d", "mom_20d", "mom_60d",
                "ma_dev_20", "ma_dev_60", "vol_dispersion", "corr_to_mkt_60d",
                "downside_vol_20d", "max_drawdown_60d",
                "skew_20d", "kurt_20d", "amplitude_1d", "reversal_5d",
                "breakout_20", "trend_slope_20", "liquidity_20d",
                "pmi_manufacturing", "cpi_yoy", "m2_yoy", "shibor_3m"]:
        fc[col] = feat[col] if col in feat.columns else np.nan
    # 陈旧度列在 as-of 里叫「指标列名 + _staleness_days」，表里是简写。
    # 值列在而陈旧度列不在，说明映射写错，直接失败。
    staleness_map = {
        "pmi_staleness_days": "pmi_manufacturing_staleness_days",
        "cpi_staleness_days": "cpi_yoy_staleness_days",
        "m2_staleness_days": "m2_yoy_staleness_days",
        "shibor_staleness_days": "shibor_3m_staleness_days",
    }
    for out_col, src_col in staleness_map.items():
        if src_col not in feat.columns:
            if src_col.rsplit("_staleness_days", 1)[0] in feat.columns:
                raise KeyError(f"指标值已存在，但陈旧度列 {src_col} 不存在")
            log(f"  WARN {out_col}: 本批无该指标，写 -1 哨兵")
            fc[out_col] = -1
            continue
        fc[out_col] = feat[src_col].astype("int16")
    fc["feature_version"] = feat["feature_version"]
    fc["computed_at"] = pd.to_datetime(feat["computed_at"]).dt.strftime("%Y-%m-%d %H:%M:%S")
    fc["available_at"] = pd.to_datetime(feat["available_at"]).dt.strftime("%Y-%m-%d %H:%M:%S")
    return fc


def bars_with_crossasset(bars: pd.DataFrame) -> pd.DataFrame:
    """把已落盘的债券、商品、汇率并进特征输入。行情表本身仍由后面的导出单独写。"""
    xa = load_crossasset()
    if xa is None or not len(xa):
        return bars
    extra = pd.DataFrame({
        "symbol": xa["symbol"].to_numpy(),
        "date": pd.to_datetime(xa["trade_date"]).to_numpy(),
        "open": xa["open"].to_numpy(),
        "high": xa["high"].to_numpy(),
        "low": xa["low"].to_numpy(),
        "close": xa["close"].to_numpy(),
        "volume": xa["volume"].to_numpy(),
        "amount": xa["amount"].to_numpy(),
        "asset_type": xa["asset_type"].to_numpy(),
        "name": xa["symbol"].to_numpy(),
    })
    return pd.concat([bars, extra], ignore_index=True)


# ============================================================
# 7. 写 TSV（灌库用）
# ============================================================
# ============================================================
# 8. 新闻 + 情绪打分
# ============================================================
def build_news(inst_names: dict[str, str]) -> tuple[pd.DataFrame | None, pd.DataFrame | None]:
    p = os.path.join(RAW, "news_items.csv")
    if not os.path.exists(p):
        log("news_items.csv 不存在——新闻表留空（不伪造）")
        return None, None
    n = pd.read_csv(p)
    n["publish_time"] = pd.to_datetime(n["publish_time"])
    n["available_at"] = pd.to_datetime(n["available_at"])
    # 时点守卫：新闻不得早于发布。若源给了更早的 available_at 视为异常，
    # 这里统一收敛到 publish_time 并在 notes 中说明，而不是默默放行。
    bad = int((n["available_at"] < n["publish_time"]).sum())
    if bad:
        log(f"  WARN: {bad} rows had available_at < publish_time -> clamped to publish_time")
        n["available_at"] = n["publish_time"]
    n["summary"] = n["summary"].fillna("").astype(str)
    n["title"] = n["title"].fillna("").astype(str)
    n["entities"] = n["entities"].fillna("").astype(str)
    n["source_name"] = n["source_name"].fillna("unknown").astype(str)
    n["url"] = n["url"].fillna("").astype(str)
    n["content_ref"] = ""

    rows = [score_one(t, s) for t, s in zip(n["title"], n["summary"])]
    sent = pd.DataFrame(rows)
    sent.insert(0, "doc_id", n["doc_id"].values)

    log(f"news: {len(n)} rows / {n.channel.nunique()} channels / "
        f"{n.publish_time.min()}~{n.publish_time.max()}")
    log(f"  sentiment labels: {sent.sentiment_label.value_counts().to_dict()}")
    return n, sent


# ============================================================
# 9. 资金流
# ============================================================
def build_fund_flow(inst_names: dict[str, str]) -> pd.DataFrame | None:
    files = sorted(glob.glob(os.path.join(RAW, "flow", "*.csv")))
    if not files:
        log("flow 目录为空——资金流留空（不伪造）")
        return None
    frames = []
    for f in files:
        d = pd.read_csv(f)
        d = d.rename(columns={c: c.strip() for c in d.columns})
        frames.append(d)
    f = pd.concat(frames, ignore_index=True)
    f.columns = [re.sub(r"（.*?）", "", c).strip() for c in f.columns]
    ren = {"小单净流入金额": "small_net", "中单净流入金额": "medium_net",
           "大单净流入金额": "large_net", "特大单净流入金额": "super_large_net",
           "主力净流入": "main_net_inflow"}
    f = f.rename(columns=ren)
    if "date" not in f.columns:
        log("  WARN: fund_flow 无 date 列，跳过")
        return None
    f["trade_date"] = pd.to_datetime(f["date"])
    f["security_code"] = f["security_code"].astype(str)
    f["security_name"] = f["security_code"].map(
        lambda c: inst_names.get(f"{c.split('.')[0]}.{c.split('.')[-1]}", ""))
    f["available_at"] = f["trade_date"] + pd.Timedelta(hours=15, minutes=0)
    f["source"] = "GANGTISE_FUNDFLOW"
    f["data_class"] = "PUBLIC"
    f["main_net_ratio"] = np.nan  # 源未提供占比，不自行用成交量推算
    f = f.drop_duplicates(subset=["trade_date", "security_code"])
    log(f"fund_flow: {len(f)} rows / {f.security_code.nunique()} symbols / "
        f"{f.trade_date.min().date()}~{f.trade_date.max().date()}")
    return f


FREQ_MAP = {"月": "M", "日": "D", "天": "D", "周": "W", "星期": "W",
            "季": "Q", "季度": "Q", "年": "A"}


def to_freq_enum(v: str) -> str:
    """聚源返回的频率是中文（月/日/周/季），MySQL 侧是 ENUM('D','W','M','Q')。
    直接 .str[0] 取首字会得到「月」，然后 MySQL 报 1265 Data truncated。"""
    s = str(v).strip()
    if s in FREQ_MAP:
        return FREQ_MAP[s]
    m = s[:1].upper()
    return m if m in {"D", "W", "M", "Q", "A"} else "M"


def ts(df: pd.DataFrame, path: str) -> None:
    df.to_csv(path, sep="\t", index=False, encoding="utf-8", na_rep="\\N")
    log(f"  wrote {os.path.basename(path)}: {len(df)} rows")


def load_crossasset() -> pd.DataFrame | None:
    """跨资产 MCP 落盘 → 与 ods.market_bar 同构的附加行（BOND/COMMODITY/FX）。"""
    path = os.path.join(RAW, "crossasset", "crossasset_daily.csv")
    if not os.path.exists(path):
        return None
    d = pd.read_csv(path)
    if d.empty:
        return None
    records = []
    for raw in d.to_dict("records"):
        bar = crossasset_row_to_bar(raw)
        code = str(raw["indicator_code"]).strip()
        records.append(bar_ods_row(bar, lineage_key=f"mcp:jy/macro:{code}"))
    out = pd.DataFrame(records)
    log(f"crossasset: {len(out)} rows / classes={out.asset_type.value_counts().to_dict()}")
    return out


def main() -> None:
    log("=== 1. bars ===")
    bars = load_bars()
    bars = quality_flags(bars)

    hs300 = set()
    hp = os.path.join(RAW, "hs300_constituents.csv")
    if os.path.exists(hp):
        hs300 = set(pd.read_csv(hp)["security_code"])

    log("=== 2. calendar ===")
    cal = build_calendar(bars)
    log("=== 3. instruments ===")
    inst = build_instruments(bars, hs300)
    log("=== 4. breadth ===")
    breadth = build_breadth(bars)
    log("=== 5. macro ===")
    macro = load_macro()
    log("=== 6. features ===")
    feat = build_features(bars_with_crossasset(bars), macro, breadth)

    # ── ClickHouse: ods.market_bar ──
    quote_rows = []
    for rec in bars.to_dict("records"):
        bar = quote_row_to_bar({
            "symbol": rec["symbol"],
            "asset_type": rec["asset_type"],
            "trade_date": rec["date"],
            "open": rec["open"],
            "high": rec["high"],
            "low": rec["low"],
            "close": rec["close"],
            "volume": rec["volume"],
            "source": rec.get("fetch_source") or "GANGTISE",
            "available_at": pd.Timestamp(rec["date"]).strftime("%Y-%m-%d ") + CLOSE_TS,
            "quality_flags": rec["quality_flags"],
        })
        origin = str(rec.get("fetch_source") or "GANGTISE").lower()
        quote_rows.append(bar_ods_row(
            bar,
            amount=rec["amount"],
            adj_mode=rec["adj_mode"],
            lineage_key=f"mcp:{origin}/quote:{rec['symbol']}",
        ))
    ch_bars = pd.DataFrame(quote_rows)
    xa = load_crossasset()
    if xa is not None and len(xa):
        ch_bars = pd.concat([ch_bars, xa], ignore_index=True)
    log("=== 7. emit ===")
    ts(ch_bars, os.path.join(STAGE, "ch_market_bar.tsv"))

    # ── ClickHouse: ods.market_breadth ──
    bb = breadth.copy()
    bb["trade_date"] = bb["trade_date"].dt.strftime("%Y-%m-%d")
    bb["available_at"] = bb["trade_date"] + " " + CLOSE_TS
    ts(bb, os.path.join(STAGE, "ch_market_breadth.tsv"))

    # ── ClickHouse: ods.macro_indicator ──
    if macro is not None and len(macro):
        mc = pd.DataFrame({
            "indicator_code": macro["indicator_code"].astype(str),
            "indicator_name": macro["indicator_name"].astype(str),
            "frequency": macro["frequency"].astype(str),
            "unit": macro["unit"].astype(str),
            "period_end": macro["period_end"].dt.strftime("%Y-%m-%d"),
            "release_date": macro["release_date"].dt.strftime("%Y-%m-%d"),
            "release_date_source": macro["release_date_source"].astype(str),
            "value": macro["value"],
            "available_at": macro["available_at"].dt.strftime("%Y-%m-%d ") + MACRO_PUBLISH_TS,
            "stat_source": macro["source"].astype(str),
        })
        ts(mc, os.path.join(STAGE, "ch_macro.tsv"))

    # ── ClickHouse: dws.daily_features ──
    ts(feature_load_frame(feat), os.path.join(STAGE, "ch_daily_features.tsv"))

    # ── MySQL ──
    ts(cal, os.path.join(STAGE, "my_calendar.tsv"))
    mi = inst.copy()
    ts(mi, os.path.join(STAGE, "my_instrument.tsv"))
    if macro is not None and len(macro):
        mm = pd.DataFrame({
            "indicator_code": macro["indicator_code"].astype(str),
            "indicator_name": macro["indicator_name"].astype(str),
            "frequency": macro["frequency"].map(to_freq_enum),
            "unit": macro["unit"].astype(str),
            "period_end": macro["period_end"].dt.strftime("%Y-%m-%d"),
            "release_date": macro["release_date"].dt.strftime("%Y-%m-%d"),
            "release_date_source": macro["release_date_source"].astype(str),
            "value": macro["value"],
            "yoy": np.nan, "mom": np.nan,
            "available_at": macro["available_at"].dt.strftime("%Y-%m-%d %H:%M:%S"),
            "stat_source": macro["source"].astype(str),
            "data_class": "PUBLIC",
        })
        ts(mm, os.path.join(STAGE, "my_macro.tsv"))

    # ── 新闻 + 情绪 ──
    names = dict(zip(inst["symbol"], inst["name"]))
    news, sent = build_news(names)
    if news is not None:
        nn = pd.DataFrame({
            "doc_id": news["doc_id"].astype(str),
            "title": news["title"].astype(str),
            "summary": news["summary"].astype(str),
            "publish_time": news["publish_time"].dt.strftime("%Y-%m-%d %H:%M:%S"),
            "available_at": news["available_at"].dt.strftime("%Y-%m-%d %H:%M:%S"),
            "source_name": news["source_name"].astype(str),
            "channel": news["channel"].astype(str),
            "category": news["category"].astype(str),
            "entities": news["entities"].astype(str),
            "url": news["url"].astype(str),
            "content_ref": "",
            "data_class": "PUBLIC",
        })
        ts(nn, os.path.join(STAGE, "my_news.tsv"))
        ts(sent, os.path.join(STAGE, "my_news_sentiment.tsv"))

    # ── 资金流 ──
    ff = build_fund_flow(names)
    if ff is not None:
        ffd = pd.DataFrame({
            "trade_date": ff["trade_date"].dt.strftime("%Y-%m-%d"),
            "security_code": ff["security_code"].str.split(".").str[0],
            "security_name": ff["security_name"].astype(str),
            "main_net_inflow": ff["main_net_inflow"],
            "main_net_ratio": ff["main_net_ratio"],
            "super_large_net": ff["super_large_net"],
            "large_net": ff["large_net"],
            "medium_net": ff["medium_net"],
            "small_net": ff["small_net"],
            "available_at": ff["available_at"].dt.strftime("%Y-%m-%d %H:%M:%S"),
            "source": ff["source"],
            "data_class": ff["data_class"],
        })
        ts(ffd, os.path.join(STAGE, "my_fund_flow.tsv"))

    summary = {
        "bars_rows": int(len(bars)), "bars_symbols": int(bars.symbol.nunique()),
        "bar_days": int(bars.date.nunique()),
        "date_min": str(bars.date.min().date()), "date_max": str(bars.date.max().date()),
        "calendar_rows": int(len(cal)), "trading_days": int(cal.is_trading_day.sum()),
        "instruments": int(len(inst)),
        "breadth_rows": int(len(breadth)), "feature_rows": int(len(feat)),
        "macro_rows": 0 if macro is None else int(len(macro)),
    }
    with open(os.path.join(STAGE, "_summary.json"), "w") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    log("SUMMARY " + json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()