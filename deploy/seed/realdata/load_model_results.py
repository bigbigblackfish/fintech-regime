#!/usr/bin/env python3
"""把模型层试算结果写入 ClickHouse（供 WEB 展现与后续分析）。

幂等：写入前按 model_version 逐条 DROP PARTITION，再灌。
"""
from __future__ import annotations

import json
import os
from datetime import datetime
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
RAW = HERE / "raw" / "model"
ROOT = HERE.parents[2]

ENV = {}
for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        ENV[k.strip()] = v.strip().strip('"').strip("'")

USER, PWD = ENV["CH_USER"], ENV["CH_PASSWORD"]


def ch(sql: str) -> str:
    r = subprocess.run(
        ["curl", "-s", "-u", f"{USER}:{PWD}", "--data-binary", sql, f"http://localhost:{ENV.get('CH_HTTP_PORT', '8123')}/"],
        capture_output=True, text=True)
    out = (r.stdout or "").strip()
    if out.startswith("Code:") or ("Exception" in out[:200]):
        raise RuntimeError(f"CH error:\n{out[:800]}")
    return out


def ch_insert(table: str, cols: list, rows: list) -> None:
    """通过容器内 clickhouse-client 以 TSV 提交。

    为什么不用 HTTP + VALUES：
    · 命令行传 SQL 撞 ARG_MAX（108,600 行直接 errno 7）；
    · HTTP 的 VALUES 解析器会在内存里构建 ValuesBlock，本机 ClickHouse 是 lowmem
      profile（上限约 953MB，实测常驻已 725MB），5000 行宽表即触发 Code 241。
    clickhouse-client 的 TSV 解析是流式的，内存占用低一个数量级。
    """
    def cell(v) -> str:
        if isinstance(v, str) and v.strip().lower() in ("now()", "today()"):
            # TSV 不接受空 DateTime（即便列有 DEFAULT），必须给实际时刻
            return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if v is None or (isinstance(v, float) and pd.isna(v)):
            return "\\N"                # NULL
        if isinstance(v, bool):
            return "1" if v else "0"
        if isinstance(v, (int, np.integer)):
            return str(int(v))
        if isinstance(v, (float, np.floating)):
            return f"{float(v):.10g}"
        return str(v).replace("\\", "/").replace("\t", " ").replace("\n", " ")

    body = "\n".join("\t".join(cell(c) for c in r) for r in rows) + "\n"
    sql = f"INSERT INTO {table} ({','.join(cols)}) FORMAT TabSeparated"
    r = subprocess.run(
        ["docker", "exec", "-i", "ch-regime", "clickhouse-client",
         "--user", USER, "--password", PWD, "--query", sql],
        input=body, capture_output=True, text=True)
    err = "\n".join(l for l in (r.stderr or "").splitlines() if "Password" not in l)
    if r.returncode != 0 or "Exception" in err:
        raise RuntimeError(f"CH insert error:\n{err[:800]}")


def esc(v) -> str:
    # now() 等 SQL 表达式必须原样透传，不能当字符串字面量
    if isinstance(v, str) and v.strip().lower() in ("now()", "today()"):
        return v.strip()
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "NULL"
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, (int, np.integer)):
        return str(int(v))
    if isinstance(v, (float, np.floating)):
        return repr(float(v))
    s = str(v).replace("\\", "\\\\").replace("'", "\\'")
    return f"'{s}'"


def insert(table: str, cols: list, rows: list, chunk: int = 5000):
    """分批插入。两个约束：
    · 108,600 行一次性拼进 HTTP body 会超出命令行参数长度上限
    · 单块过大又会被 ClickHouse 内存上限掐断（lowmem profile 约 953MB，
      实测 2000 行 × 宽表已触发 Code 241 MEMORY_LIMIT_EXCEEDED）
    故按 250 行一批。"""
    if not rows:
        return 0
    total = 0
    for i in range(0, len(rows), chunk):
        part = rows[i:i + chunk]
        ch_insert(table, cols, part)
        total += len(part)
    return total


def drop_range(table: str, datecol: str, lo: str, hi: str, keys: str = "",
               partition_prefix: str | None = None):
    """逐条 DROP PARTITION。

    三点必须坚持（均有真实事故依据）：
    1. **先查 system.parts 拿到真实存在的分区**，再逐条删除。ClickHouse 24.3 不支持
       `DROP PARTITION IF EXISTS`，直接拼接会语法报错（Code 62）。
    2. **逐条删，不合并成一条 IN**。批量 DROP 曾静默失效，导致物理重复
       （ods.market_bar 唯一率一度掉到 86.25%）。
    3. **分区键字段数必须与分区 id 拆分一致**。多字段分区
       （如 `(model_version, toYYYYMM(trade_date))`）必须用 `DROP PARTITION tuple(...)`，
       否则报 Code 248「Wrong number of fields」。system.parts 的 partition id 用 `_`
       连接各字段值，按「最后一个 `_`」拆分可还原。
    """
    db, tbl = table.split(".")
    key_expr = ch("SELECT partition_key FROM system.tables "
                  f"WHERE database='{db}' AND table='{tbl}'").strip()
    n_fields = 0 if not key_expr else len([x for x in key_expr.split(",") if x.strip()])
    if n_fields == 0:
        return 0  # 无分区表，无法按分区撤销

    parts = ch("SELECT DISTINCT partition FROM system.parts "
               f"WHERE database='{db}' AND table='{tbl}' AND active")
    wanted = sorted({p.strip() for p in parts.split("\n") if p.strip()})
    if partition_prefix:
        # 多字段分区 id 形如 ('hmm-gauss-diag-v1',202401)；
        # **必须按 model_version 过滤**，否则会删掉同月其他模型版本的分区。
        # 真实事故：灌 pelt-l2-v1 时把 pelt-rbf-v1 的 8 个分区全删了（9 行 → 1 行）。
        wanted = [p for p in wanted
                  if partition_prefix in p]
    n = 0
    for p in wanted:
        # system.parts 返回值中的字符串带转义反斜杠，还原后再拼 SQL
        p = p.replace("\\'", "'")
        if p.startswith("(") and p.endswith(")"):
            # ClickHouse 24.3 对多字段分区已直接渲染为 ('model_version',202401)
            ch(f"ALTER TABLE {table} DROP PARTITION {p}")
        elif n_fields == 1:
            ch(f"ALTER TABLE {table} DROP PARTITION '{p}'")
        else:
            head, _, tail = p.rpartition("_")
            if not head:
                raise RuntimeError(f"无法拆解多字段分区 id: {p!r} (partition_key={key_expr})")
            ch(f"ALTER TABLE {table} DROP PARTITION tuple('{head}', {tail})")
        n += 1
    return n


def date_range(col: str) -> tuple:
    v = ch(f"SELECT toString(min({col})), toString(max({col})) FROM {{t}}")
    return v.split("\t")


# ------------------------------------------------------------------ M1 HMM
def load_hmm() -> None:
    total = 0
    for tag in ("v1", "v2"):
        f = RAW / f"hmm_states_{tag}.csv"
        if not f.exists():
            continue
        df = pd.read_csv(f)
        p = json.loads((RAW / f"hmm_params_{tag}.json").read_text(encoding="utf-8"))
        mv = p.get("model_version") or f"hmm-gauss-diag-{tag}"
        span = int(p.get("ema_span", 1))
        d0, d1 = df.trade_date.min(), df.trade_date.max()
        dropped = drop_range("ads.regime_hmm", "trade_date", d0, d1,
                             partition_prefix=mv)
        rows = []
        for _, r in df.iterrows():
            rows.append([r["trade_date"], mv, span, int(r["hmm_state"]), r["regime_label"],
                         float(r["posterior"]), int(r["wf_state"]), float(r["wf_posterior"]),
                         float(r["bench_ret"]) if pd.notna(r["bench_ret"]) else None,
                         "now()", "now()"])
        n = insert("ads.regime_hmm",
                   ["trade_date", "model_version", "ema_span", "hmm_state", "regime_label",
                    "posterior", "wf_state", "wf_posterior", "bench_ret", "computed_at", "available_at"],
                   rows)
        total += n
        print(f"  ads.regime_hmm[{mv}]  drop {dropped} 分区, 写入 {n} 行")
    print(f"  → ads.regime_hmm 合计 {total} 行")


# ------------------------------------------------------------------ M2 PELT
def load_changepoint() -> None:
    f = RAW / "changepoints.csv"
    if not f.exists():
        return
    df = pd.read_csv(f)
    meta = json.loads((RAW / "changepoint_meta.json").read_text(encoding="utf-8"))
    series_mv = {"vol_20d": "pelt-rbf-v1", "mkt_ret_1d": "pelt-l2-v1"}
    pen = {k: v["penalty"] for k, v in meta["series_results"].items()}
    total = 0
    for series, mv in series_mv.items():
        sub = df[df.series == series]
        if sub.empty:
            continue
        d0, d1 = sub.start_date.min(), sub.start_date.max()
        dropped = drop_range("ads.changepoint_segment", "trade_date", d0, d1,
                             partition_prefix=mv)
        rows = [[r["start_date"], mv, series, int(r["segment_id"]), r["start_date"], r["end_date"],
                 int(r["n_days"]), float(r["mean"]), float(r["ann_vol"]),
                 int(bool(r["is_changepoint_start"])), float(pen.get(series, 0)), "now()"]
                for _, r in sub.iterrows()]
        n = insert("ads.changepoint_segment",
                   ["trade_date", "model_version", "series", "segment_id", "start_date",
                    "end_date", "n_days", "seg_mean", "seg_ann_vol", "is_changepoint_start",
                    "penalty", "computed_at"], rows)
        total += n
        print(f"  ads.changepoint_segment[{mv}/{series}]  drop {dropped} 分区, 写入 {n} 行")
    print(f"  → ads.changepoint_segment 合计 {total} 行")


# ------------------------------------------------------------------ M3 因子
def load_xs() -> None:
    f = RAW / "xs_scores.csv"
    if not f.exists():
        return
    df = pd.read_csv(f).sort_values(["trade_date", "symbol"]).reset_index(drop=True)
    mv = "xs-factor-v1"
    d0, d1 = df.trade_date.min(), df.trade_date.max()
    dropped = drop_range("dws.stock_factor_score", "trade_date", d0, d1,
                         partition_prefix=mv)
    zcols = [c for c in df.columns if c.startswith("z_")]
    rows = []
    for _, r in df.iterrows():
        rows.append([r["trade_date"], r["symbol"], mv, r.get("method", "equal_weight"),
                     float(r["score"]), int(r["n_valid_factors"])]
                    + [float(r[c]) if c in r and pd.notna(r[c]) else None for c in zcols]
                    + ["now()", "now()"])
    n = insert("dws.stock_factor_score",
               ["trade_date", "symbol", "model_version", "method", "score", "n_valid_factors"]
               + zcols + ["computed_at", "available_at"], rows)
    print(f"  dws.stock_factor_score[{mv}]  drop {dropped} 分区, 写入 {n} 行")


# ------------------------------------------------------------------ 指标
def load_metrics() -> None:
    rows = []

    for tag in ("v1", "v2"):
        fp = RAW / f"hmm_params_{tag}.json"
        if not fp.exists():
            continue
        p = json.loads(fp.read_text(encoding="utf-8"))
        mv = p.get("model_version") or f"hmm-gauss-diag-{tag}"

        def add(group, name, val):
            num = val if isinstance(val, (int, float)) and not isinstance(val, bool) else None
            rows.append([mv, group, name, str(val), num, "now()"])

        add("fit", "n_states", p["n_states"])
        add("fit", "bic", p["bic"])
        add("fit", "aic", p["aic"])
        add("fit", "loglik", p["loglik"])
        add("fit", "ema_span", p.get("ema_span", 1))
        add("fit", "n_days_total", p["n_days_total"])
        add("fit", "bic_candidates", json.dumps(p["candidate_scores"], ensure_ascii=False))
        add("persistence", "theoretical_expected_duration",
            json.dumps(p.get("persistence_profile", {}).get("theoretical_expected_duration", {})))
        add("persistence", "empirical_median_duration",
            p.get("persistence_profile", {}).get("empirical_median_duration"))
        add("persistence", "empirical_mean_duration",
            p.get("persistence_profile", {}).get("empirical_mean_duration"))
        add("persistence", "n_switches", p.get("persistence_profile", {}).get("n_switches"))
        add("persistence", "verdict", p.get("persistence_profile", {}).get("verdict"))
        add("oos", "oos_is_ratio", p.get("oos_is_ratio"))
        add("oos", "oos_loglik_total", p.get("oos_loglik_total"))
        add("oos", "oos_n_samples", p.get("oos_n_samples"))
        add("oos", "state_perf_out_of_sample",
            json.dumps(p.get("oos_state_perf", {}), ensure_ascii=False))
        add("in_sample", "state_perf", json.dumps(p.get("in_sample_state_perf", {}), ensure_ascii=False))
        add("config", "training_window", json.dumps(p.get("training_window", [])))
        add("config", "oos_window", json.dumps(p.get("oos_window", [])))
        add("config", "feature_names", json.dumps(p.get("feature_names", [])))

    # PELT
    mp = RAW / "changepoint_meta.json"
    if mp.exists():
        meta = json.loads(mp.read_text(encoding="utf-8"))
        for series, blk in meta["series_results"].items():
            mv = "pelt-rbf-v1" if series == "vol_20d" else "pelt-l2-v1"
            rows.append([mv, "changepoint", "n_bkps", str(blk["n_bkps"]), float(blk["n_bkps"]), "now()"])
            rows.append([mv, "changepoint", "penalty", str(blk["penalty"]), float(blk["penalty"]), "now()"])
            rows.append([mv, "changepoint", "cost", str(blk["cost"]), float(blk["cost"]), "now()"])
        for series, a in meta.get("hmm_alignment", {}).items():
            mv = "pelt-rbf-v1" if series == "vol_20d" else "pelt-l2-v1"
            rows.append([mv, "alignment", "hmm_match_rate", str(a.get("match_rate")),
                         float(a["match_rate"]) if a.get("match_rate") is not None else None, "now()"])
            rows.append([mv, "alignment", "hmm_mean_distance_days", str(a.get("mean_distance_days")),
                         float(a["mean_distance_days"]) if a.get("mean_distance_days") is not None else None, "now()"])
        rows.append(["pelt-rbf-v1", "sensitivity", "penalty_sweep",
                     json.dumps(meta.get("penalty_sweep_vol20d", []), ensure_ascii=False), None, "now()"])

    # 因子
    mx = RAW / "xs_metrics.json"
    if mx.exists():
        m = json.loads(mx.read_text(encoding="utf-8"))
        mv = "xs-factor-v1"
        for rec in m.get("ic_full_sample", []):
            rows.append([mv, "factor_ic", f"{rec['factor']}_ic_mean", str(rec["ic_mean"]),
                         float(rec["ic_mean"]) if rec["ic_mean"] is not None else None, "now()"])
            rows.append([mv, "factor_ic", f"{rec['factor']}_ic_ir", str(rec["ic_ir"]),
                         float(rec["ic_ir"]) if rec["ic_ir"] is not None else None, "now()"])
        for rec in m.get("ic_train_window", []):
            rows.append([mv, "factor_ic_train", f"{rec['factor']}_ic_mean", str(rec["ic_mean"]),
                         float(rec["ic_mean"]) if rec["ic_mean"] is not None else None, "now()"])
        rows.append([mv, "config", "forward_return_definition",
                     "fwd_ret_h(t)=close(t+h)/close(t)-1，由 stock_close 面板构造", None, "now()"])
        rows.append([mv, "config", "caveat", m.get("caveat", ""), None, "now()"])
        for method, blk in m.get("metrics", {}).items():
            for k, v in blk["ic"].items():
                if isinstance(v, (int, float)):
                    rows.append([f"{mv}/{method}", "composite_ic", k, str(v), float(v), "now()"])
            for k, v in blk["quantile"].items():
                if isinstance(v, (int, float)):
                    rows.append([f"{mv}/{method}", "quantile", k, str(v), float(v), "now()"])

    ch("TRUNCATE TABLE ads.model_metric")
    n = insert("ads.model_metric",
               ["model_version", "metric_group", "metric_name", "metric_value", "metric_num", "evaluated_at"],
               rows)
    print(f"  ads.model_metric 写入 {n} 行")


def main() -> None:
    print("模型结果入库 ads / dws")
    load_hmm()
    load_changepoint()
    load_xs()
    load_metrics()
    print("\n完成。校验：")
    for t in ("ads.regime_hmm", "ads.changepoint_segment", "dws.stock_factor_score", "ads.model_metric"):
        print(f"  {t:<28} raw={ch(f'SELECT count() FROM {t}')}  "
              f"FINAL={ch(f'SELECT count() FROM {t} FINAL')}")


if __name__ == "__main__":
    main()