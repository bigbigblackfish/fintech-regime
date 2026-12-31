#!/usr/bin/env python3
"""增量 ETL —— 专供 Docker 调度（INCREMENTAL / ETL_LOAD）使用。

与 etl_transform.py（本机低频率全量重建）分流：
  - 本脚本按 ingestion_watermark 只读 lookback 窗，只写出新增日；
  - 不改写 dim_calendar / dim_instrument（避免小窗覆盖整表）；
  - 峰值按「标的数 × (约 90 自然日)」，适配 worker 512m。

用法：
  python etl_transform_incremental.py
  python etl_transform_incremental.py --emit-after 2026-09-30
"""
from __future__ import annotations

import argparse
import csv
import glob
import json
import os
import sys
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "packages"))

from core.adapters import VALUE_KIND  # noqa: E402
from etl_transform import (  # noqa: E402
    CLOSE_TS,
    MACRO_PUBLISH_TS,
    RAW,
    STAGE,
    bars_with_crossasset,
    build_breadth,
    build_features,
    feature_load_frame,
    load_crossasset,
    load_macro,
    log,
    quality_flags,
    ts,
)
from instrument_meta import load_index_meta  # noqa: E402
from update_orchestrator import mysql  # noqa: E402

# 特征最大窗 60 交易日；用 90 自然日覆盖节假日，避免 lookback 不足
LOOKBACK_CALENDAR_DAYS = 90
os.makedirs(STAGE, exist_ok=True)


def _parse_wm_date(raw: str) -> date | None:
    text = (raw or "").strip()
    if not text or text.upper() in {"NONE", "NULL", "\\N"}:
        return None
    return date.fromisoformat(text[:10])


def read_watermark(dataset: str, target: str) -> date | None:
    row = mysql(
        "SELECT IFNULL(DATE_FORMAT(last_period_end,'%Y-%m-%d'),'NONE') "
        f"FROM ingestion_watermark WHERE dataset='{dataset}' AND target='{target}' LIMIT 1",
        True,
    ).strip()
    return _parse_wm_date(row)


def resolve_cuts(emit_after: date | None) -> tuple[date, date, date]:
    """返回 (lookback_start, bar_emit_after, feat_emit_after)。emit 为严格大于。"""
    if emit_after is not None:
        bar_cut = feat_cut = emit_after
    else:
        bar_cut = read_watermark("ods.market_bar", "ALL")
        feat_cut = read_watermark("dws.daily_features", "real-feat-v1")
        if bar_cut is None and feat_cut is None:
            raise SystemExit(
                "增量 ETL 缺少水位（ods.market_bar/ALL 与 dws.daily_features/real-feat-v1）。"
                "请先在本机跑全量 etl_transform.py + load_real_data.sh 建立基线。"
            )
        if bar_cut is None:
            bar_cut = feat_cut
        if feat_cut is None:
            feat_cut = bar_cut
    assert bar_cut is not None and feat_cut is not None
    earliest = min(bar_cut, feat_cut)
    lookback = earliest - timedelta(days=LOOKBACK_CALENDAR_DAYS)
    log(f"cuts: bar_emit>{bar_cut} feat_emit>{feat_cut} lookback>={lookback}")
    return lookback, bar_cut, feat_cut


def _guess_source_from_name(path: str) -> str:
    name = os.path.basename(path).lower()
    if name.endswith("_wind.csv") or "_wind_" in name:
        return "WIND"
    if name.endswith("_tinysoft.csv") or "_tinysoft_" in name:
        return "TINYSOFT"
    if name.endswith("_gangtise.csv") or "_gangtise_" in name:
        return "GANGTISE"
    return ""


def _read_quote_csv(path: str) -> pd.DataFrame:
    """逐文件独立解析。表头 12 列、个别行多出 source 时仍读入，不拖垮整次入库。"""
    with open(path, encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh)
        try:
            header = [cell.strip() for cell in next(reader)]
        except StopIteration:
            return pd.DataFrame()
        rows: list[list[str]] = []
        widened = False
        for lineno, row in enumerate(reader, start=2):
            if not any(cell.strip() for cell in row):
                continue
            if len(row) == len(header) + 1 and "source" not in header:
                if not widened:
                    log(f"quote csv extra column {os.path.basename(path)}:{lineno} -> source")
                    widened = True
                header = header + ["source"]
                for prev in rows:
                    prev.append("")
            if len(row) < len(header):
                row = row + [""] * (len(header) - len(row))
            elif len(row) > len(header):
                log(f"quote csv trim {os.path.basename(path)}:{lineno} {len(row)}->{len(header)}")
                row = row[:len(header)]
            rows.append(row)
    if not rows:
        return pd.DataFrame(columns=header)
    return pd.DataFrame(rows, columns=header)


def _normalize_quote_frame(d: pd.DataFrame, path: str) -> pd.DataFrame:
    qfq = any(str(c).endswith("(前复权)") for c in d.columns)
    if qfq:
        d = d.rename(columns={
            c + "(前复权)": c
            for c in ["开盘价", "最高价", "最低价", "收盘价", "收盘价/最新价", "昨收价", "涨跌额", "涨跌幅"]
            if c + "(前复权)" in d.columns
        })
    if "收盘价/最新价" in d.columns and "收盘价" not in d.columns:
        d = d.rename(columns={"收盘价/最新价": "收盘价"})
    keep = ["security_abbr", "security_code", "date", "开盘价", "最高价",
            "最低价", "收盘价", "昨收价", "涨跌额", "涨跌幅", "成交量", "成交额"]
    if "source" in d.columns:
        keep.append("source")
    missing = [c for c in keep if c not in d.columns and c != "source"]
    if missing:
        log(f"skip quote csv missing {missing} in {os.path.basename(path)}")
        try:
            from core.run_log import current_trace_id, emit

            tid = current_trace_id()
            if tid:
                emit(
                    "ingestion", "WARN", "etl",
                    f"skip quote csv missing cols in {os.path.basename(path)}",
                    trace_id=tid, actor="runner", status="RUNNING", write_minio=False,
                )
        except Exception:  # noqa: BLE001
            pass
        return pd.DataFrame()
    present = [c for c in keep if c in d.columns]
    d = d[present].copy()
    if "source" not in d.columns:
        guessed = _guess_source_from_name(path)
        d["source"] = guessed or "GANGTISE"
    for col in ("开盘价", "最高价", "最低价", "收盘价", "昨收价", "涨跌额", "涨跌幅", "成交量", "成交额"):
        if col in d.columns:
            d[col] = pd.to_numeric(d[col].replace("", pd.NA), errors="coerce")
    d["date"] = pd.to_datetime(d["date"], errors="coerce")
    d = d.dropna(subset=["date", "security_code"])
    d["adj_mode"] = "qfq" if qfq else "raw"
    return d


def load_bars_since(lookback_start: date) -> pd.DataFrame:
    """每个行情文件单独规范化后再合并。不同源的列数不一致也不会互相污染。"""
    frames: list[pd.DataFrame] = []
    lb = pd.Timestamp(lookback_start)
    files = sorted(glob.glob(os.path.join(RAW, "quotes", "*.csv")), key=os.path.getmtime)
    for f in files:
        try:
            raw = _read_quote_csv(f)
            d = _normalize_quote_frame(raw, f)
        except Exception as exc:  # noqa: BLE001 — 单文件坏了跳过，继续其他源
            log(f"skip quote csv {os.path.basename(f)}: {exc}")
            try:
                from core.run_log import current_trace_id, emit

                tid = current_trace_id()
                if tid:
                    emit(
                        "ingestion", "WARN", "etl",
                        f"skip quote csv {os.path.basename(f)}: {exc}"[:300],
                        trace_id=tid, actor="runner", status="RUNNING", write_minio=False,
                    )
            except Exception:  # noqa: BLE001
                pass
            continue
        if d.empty:
            continue
        d = d[d["date"] >= lb]
        if d.empty:
            continue
        frames.append(d)
    if not frames:
        raise SystemExit(f"lookback 窗 {lookback_start} 起无行情行——检查 raw/quotes 或水位")

    df = pd.concat(frames, ignore_index=True, sort=False)
    df = df.rename(columns={
        "security_code": "symbol",
        "security_abbr": "name",
        "开盘价": "open", "最高价": "high", "最低价": "low", "收盘价": "close",
        "昨收价": "prev_close", "涨跌额": "chg", "涨跌幅": "pct_chg",
        "成交量": "volume", "成交额": "amount",
    })
    index_meta = load_index_meta()
    df["fetch_source"] = df["source"].fillna("").astype(str).replace({"": "GANGTISE", "nan": "GANGTISE"})
    df["asset_type"] = np.where(df["symbol"].isin(index_meta.keys()), "INDEX", "EQUITY")
    df = df.sort_values(["symbol", "date"]).reset_index(drop=True)
    dup = int(df.duplicated(["symbol", "date"]).sum())
    if dup:
        log(f"collapse {dup} duplicate symbol-date, keep the newer file")
        df = df.drop_duplicates(["symbol", "date"], keep="last")
    log(f"bars window: {len(df)} rows / {df.symbol.nunique()} symbols / "
        f"{df.date.min().date()}~{df.date.max().date()} / dup={dup}")
    return df


def bars_to_ods_frame(bars: pd.DataFrame) -> pd.DataFrame:
    """向量化构造 ods.market_bar 行，避免 to_dict 逐行循环撑爆内存。"""
    dates = pd.to_datetime(bars["date"])
    asset = bars["asset_type"].astype(str)
    return pd.DataFrame({
        "symbol": bars["symbol"].astype(str),
        "trade_date": dates.dt.strftime("%Y-%m-%d"),
        "open": bars["open"].astype(float),
        "high": bars["high"].astype(float),
        "low": bars["low"].astype(float),
        "close": bars["close"].astype(float),
        "volume": bars["volume"].fillna(0).astype(float),
        "amount": bars["amount"].fillna(0).astype(float),
        "turnover_rate": 0.0,
        "adj_factor": 1.0,
        "available_at": dates.dt.strftime("%Y-%m-%d ") + CLOSE_TS,
        "source": bars["fetch_source"].astype(str) if "fetch_source" in bars.columns else "GANGTISE",
        "data_class": "PUBLIC",
        "quality_flags": bars["quality_flags"].astype(np.uint8),
        "is_real": 1,
        "asset_type": asset,
        "adj_mode": bars["adj_mode"].astype(str),
        "lineage_key": "mcp:" + (
            bars["fetch_source"].astype(str).str.lower() if "fetch_source" in bars.columns
            else "gangtise"
        ) + "/quote:" + bars["symbol"].astype(str),
        "value_kind": asset.map(lambda a: VALUE_KIND.get(a, "PRICE")),
    })


def _empty_marker(reason: str) -> None:
    path = os.path.join(STAGE, "_incremental_empty.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"empty": True, "reason": reason, "at": datetime.now().isoformat()}, f)
    log(f"EMPTY {reason}")


def main() -> None:
    ap = argparse.ArgumentParser(description="增量 ETL（调度专用）")
    ap.add_argument(
        "--emit-after",
        default=None,
        help="覆盖水位：只写出严格大于该日的行（YYYY-MM-DD）",
    )
    args = ap.parse_args()
    emit_override = date.fromisoformat(args.emit_after) if args.emit_after else None
    lookback_start, bar_cut, feat_cut = resolve_cuts(emit_override)

    # 清掉上次增量空标记，避免 load 误判
    empty_mark = os.path.join(STAGE, "_incremental_empty.json")
    if os.path.exists(empty_mark):
        os.remove(empty_mark)

    log("=== 1. bars (window) ===")
    bars = load_bars_since(lookback_start)
    bars = quality_flags(bars)

    log("=== 2. breadth ===")
    breadth_full = build_breadth(bars)
    breadth = (
        breadth_full[pd.to_datetime(breadth_full["trade_date"]).dt.date > bar_cut].copy()
        if len(breadth_full) else breadth_full
    )

    log("=== 3. macro ===")
    macro = load_macro()

    log("=== 4. features ===")
    bars_x = bars_with_crossasset(bars)
    bars_x = bars_x[pd.to_datetime(bars_x["date"]) >= pd.Timestamp(lookback_start)]
    feat = build_features(bars_x, macro, breadth_full)
    feat = feat[pd.to_datetime(feat["date"]).dt.date > feat_cut].copy()
    log(f"features emit: {len(feat)} rows (after {feat_cut})")

    log("=== 5. emit CH TSVs ===")
    bars_emit = bars[pd.to_datetime(bars["date"]).dt.date > bar_cut].copy()
    ch_bars = bars_to_ods_frame(bars_emit) if len(bars_emit) else pd.DataFrame()
    xa = load_crossasset()
    if xa is not None and len(xa):
        xa = xa.copy()
        xa["_td"] = pd.to_datetime(xa["trade_date"])
        xa = xa[xa["_td"].dt.date > bar_cut].drop(columns=["_td"])
        if len(xa):
            ch_bars = pd.concat([ch_bars, xa], ignore_index=True) if len(ch_bars) else xa
    log(f"bars emit: {len(ch_bars)} rows (after {bar_cut})")

    if len(ch_bars) == 0 and len(feat) == 0 and (breadth is None or len(breadth) == 0):
        # 清理可能残留的全量 TSV，防止增量灌库误用旧大文件
        for name in ("ch_market_bar.tsv", "ch_market_breadth.tsv",
                     "ch_daily_features.tsv", "ch_macro.tsv"):
            p = os.path.join(STAGE, name)
            if os.path.exists(p):
                os.remove(p)
        _empty_marker(f"no rows after bar>{bar_cut} feat>{feat_cut}")
        summary = {
            "mode": "incremental", "empty": True,
            "bar_cut": str(bar_cut), "feat_cut": str(feat_cut),
            "lookback_start": str(lookback_start),
            "bars_emit": 0, "feature_rows": 0, "breadth_rows": 0,
        }
        with open(os.path.join(STAGE, "_summary_incremental.json"), "w") as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)
        log("SUMMARY " + json.dumps(summary, ensure_ascii=False))
        return

    if len(ch_bars):
        ts(ch_bars, os.path.join(STAGE, "ch_market_bar.tsv"))
    else:
        p = os.path.join(STAGE, "ch_market_bar.tsv")
        if os.path.exists(p):
            os.remove(p)

    if breadth is not None and len(breadth):
        bb = breadth.copy()
        bb["trade_date"] = pd.to_datetime(bb["trade_date"]).dt.strftime("%Y-%m-%d")
        bb["available_at"] = bb["trade_date"] + " " + CLOSE_TS
        ts(bb, os.path.join(STAGE, "ch_market_breadth.tsv"))
    else:
        p = os.path.join(STAGE, "ch_market_breadth.tsv")
        if os.path.exists(p):
            os.remove(p)

    # 宏观表很小，增量也写全量片段供当月幂等覆盖（period_end 分区）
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

    if len(feat):
        ts(feature_load_frame(feat), os.path.join(STAGE, "ch_daily_features.tsv"))
    else:
        p = os.path.join(STAGE, "ch_daily_features.tsv")
        if os.path.exists(p):
            os.remove(p)

    summary = {
        "mode": "incremental", "empty": False,
        "bar_cut": str(bar_cut), "feat_cut": str(feat_cut),
        "lookback_start": str(lookback_start),
        "bars_window": int(len(bars)),
        "bars_emit": int(len(ch_bars)),
        "feature_rows": int(len(feat)),
        "breadth_rows": 0 if breadth is None else int(len(breadth)),
        "macro_rows": 0 if macro is None else int(len(macro)),
    }
    with open(os.path.join(STAGE, "_summary_incremental.json"), "w") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    log("SUMMARY " + json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
