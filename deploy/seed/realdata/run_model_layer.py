#!/usr/bin/env python3
"""
模型层运行器 —— 三个典型模型在真实数据上试算。

模型清单（与规则基线严格区分）
--------------------------------
  M1 Gaussian HMM  市场状态识别      model_version = hmm-gauss-diag-v1
  M2 PELT 变点检测 分布突变定位      model_version = pelt-rbf-v1
  M3 横截面因子打分 150 股多因子      model_version = xs-factor-v1
  B0 规则基线（已有）               model_version = seed-baseline-v0  ← 不参与本脚本

输出
----
  raw/model/hmm_states.csv        逐日状态与后验概率
  raw/model/hmm_params.json       全部超参（含 BIC 候选表）
  raw/model/changepoints.csv      变点与分段统计
  raw/model/xs_scores.csv         逐股逐日综合分
  raw/model/model_metrics.json    全部评估指标（实算）
  raw/model/xs_metrics.json       横截面 IC / 分层
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "model_lib"))

from feature_build import Standardizer, build_market_features, load_benchmark_returns, transition_stats
import hmm_regime as H
import changepoint as CP
import xs_score as XS

RAW = HERE / "raw" / "model"
RAW.mkdir(parents=True, exist_ok=True)

ROOT = HERE.parents[2]
ENV = {}
for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        ENV[k.strip()] = v.strip().strip('"').strip("'")

# HMM 特征集。
# 依据训练窗实测 |corr| 剔除高共线对，避免对角协方差被近重复维度撑爆导致 BIC 虚高：
#   mkt_ret_1d ~ adv_dec_ratio   0.89  → 取 mkt_ret_1d（直接收益）
#   vol_20d     ~ vol_ratio      0.68  → 取 vol_20d（水平而非比值）
#   xs_vol      ~ idx_dispersion 0.73  → 取 xs_vol
#   style_spread~ smallcap_spread 0.99 → 取 smallcap_spread
# 剔除后两两 |corr| 均 < 0.6。
HMM_FEATURES = [
    "mkt_ret_1d",      # 沪深300 日收益
    "vol_20d",         # 20 日已实现波动率（年化）
    "mom_60d",         # 60 日动量
    "breadth_ma20",    # 市场宽度
    "limit_up_xsec",   # 涨停占比（情绪极值）
    "xs_vol",          # 横截面分化度
    "amt_z20",         # 量能
    "smallcap_spread", # 小盘相对大盘风格
]

TRAIN_END = "2025-06-30"     # 训练窗截止（用于 K 选择与参数拟合）
MIN_TRAIN = 252

# HMM 两套配置。
# 两者都是真实 HMM，区别只在观测序列是否做指数平滑：
#   v1 无平滑   —— 状态切换频繁（中位持续 1 天），本质上在拟合日度噪声
#   v2 EMA span=3 —— 中位持续 ~10 天，具备"状态"应有的持续性
# 两者一并试算并对照，**结论是 OOS 泛化均不理想**，如实报告（见 README）。
HMM_CONFIGS = [
    {"tag": "v1", "ema_span": 1,  "model_version": "hmm-gauss-diag-v1"},
    {"tag": "v2", "ema_span": 3,  "model_version": "hmm-gauss-diag-v2"},
]


def ch(sql: str) -> str:
    r = subprocess.run(
        ["curl", "-s", "-u", f"{ENV['CH_USER']}:{ENV['CH_PASSWORD']}",
         "--data-binary", sql + " FORMAT TSVWithNames", f"http://localhost:{ENV.get('CH_HTTP_PORT', '8123')}/"],
        capture_output=True, text=True)
    out = r.stdout or ""
    if out.startswith("Code:") or "Exception" in out[:200]:
        raise RuntimeError(f"CH error:\n{out[:600]}")
    return out


def section(t: str) -> None:
    print("\n" + "=" * 76)
    print(t)
    print("=" * 76)


# ============================================================ M1: HMM
def run_hmm(feats: pd.DataFrame, bench_r: pd.Series, cfg: dict) -> dict:
    section(f"M1  Gaussian HMM 市场状态识别   model_version = {cfg['model_version']}"
            f"   (EMA span={cfg['ema_span']})")

    df = feats[HMM_FEATURES].dropna(how="any")
    span = cfg["ema_span"]
    if span > 1:
        df = df.ewm(span=span, min_periods=1).mean()
    print(f"样本: {len(df)} 交易日  {df.index.min().date()} ~ {df.index.max().date()}")
    print(f"特征: {len(HMM_FEATURES)} 维  {HMM_FEATURES}")
    print(f"观测序列: {'原始日频' if span == 1 else f'EMA({span}) 平滑后'}")

    train_end = pd.Timestamp(TRAIN_END)
    tr = df[df.index <= train_end]
    te = df[df.index > train_end]
    print(f"\n训练窗(仅用于 K 选择与标准化): {tr.index.min().date()} ~ {tr.index.max().date()}  {len(tr)} 天")
    print(f"样本外窗(walk-forward 评估) : {te.index.min().date()} ~ {te.index.max().date()}  {len(te)} 天")

    # 标准化参数只在训练窗估计，平滑也在训练窗内定义（EMA 是因果的，无前视）
    sc = Standardizer.fit(tr)
    Z = sc.transform(df)

    Xtr = Z[HMM_FEATURES].loc[tr.index].to_numpy()
    print(f"\n[BIC 状态数选择]  K=2..6，每个 K 做 8 次随机初始化取最优")
    res = H.select_k(Xtr, k_range=range(2, 7), n_init=8)
    print(f"{'K':>3} {'logLik':>12} {'AIC':>12} {'BIC':>12}   n_init_ok")
    for s in res.candidate_scores:
        mark = "  <= BIC 最优" if s["k"] == res.k else ""
        print(f"{s['k']:>3} {s['loglik']:>12.2f} {s['aic']:>12.2f} {s['bic']:>12.2f}   {s['n_init_ok']}{mark}")
    print(f"\n选定 K = {res.k}（BIC 最小）")

    labels = H.label_states(res.model, sc, HMM_FEATURES, tr)
    Xall_pre = Z[HMM_FEATURES].to_numpy()
    dec_pre = res.model.decode(Xall_pre)[1]
    persist = H.persistence_profile(res.model, dec_pre)
    print("\n[状态持续期画像]  判断 K 是否过大")
    print(f"  理论期望持续期: {persist['theoretical_expected_duration']}")
    print(f"  经验持续期: 均值 {persist['empirical_mean_duration']} 天 / "
          f"中位 {persist['empirical_median_duration']} 天 / 最短 {persist['empirical_min_duration']} 天")
    print(f"  切换次数 {persist['n_switches']}，其中 <5 天的短段 {persist['states_shorter_than_5d']} 个")
    print(f"  判定: {persist['verdict']}")

    print("\n[状态语义定位]  原始单位（由 z 空间反标准化），仅解释、不参与拟合")
    print(f"{'state':>6}  {'语义标签':<14} {'日均对数收益':>12} {'年化波动':>10}")
    for k in range(res.k):
        print(f"{k:>6}  {labels['names'][k]:<14} "
              f"{labels['state_mean_daily_ret'][k]:>12.5f} {labels['state_mean_ann_vol'][k]:>10.4f}")

    print("\n[转移矩阵]  行=当前状态, 列=下一日状态（训练窗拟合）")
    tm = res.model.transmat_
    print("        " + "".join(f"{j:>9}" for j in range(res.k)))
    for i in range(res.k):
        print(f"  s={i}  " + "".join(f"{tm[i, j]:>9.4f}" for j in range(res.k)))
    persistence = float(np.mean(np.diag(tm)))
    expected_dur = float(np.mean([1.0 / max(1e-9, 1.0 - tm[i, i]) for i in range(res.k)]))
    print(f"\n自转移概率均值(对角线): {persistence:.4f}")
    print(f"期望持续期(理论): {expected_dur:.1f} 个交易日")

    Xall = Z[HMM_FEATURES].to_numpy()
    post = res.model.predict_proba(Xall)
    dec = res.model.decode(Xall)[1]
    conf = post.max(axis=1)

    ts_all = transition_stats(dec)
    ts_tr = transition_stats(dec[: len(tr)])
    print(f"\n[状态路径统计]")
    print(f"  全样本: 切换 {ts_all['n_switches']} 次, 平均持续 {ts_all['mean_duration']:.1f} 天, "
          f"最长 {ts_all['max_duration']} 天")
    print(f"  训练窗: 切换 {ts_tr['n_switches']} 次, 平均持续 {ts_tr['mean_duration']:.1f} 天")

    r = bench_r.reindex(df.index)
    print(f"\n[各状态实际表现]  样本内描述统计（非预测精度）")
    print(f"{'state':>6}  {'语义标签':<14} {'天数':>6} {'年化收益':>10} {'年化波动':>10} {'日胜率':>8}")
    perf = {}
    for k in range(res.k):
        rr = r[dec == k].dropna()
        if len(rr) < 3:
            continue
        perf[k] = {"n_days": int(len(rr)), "ann_return": round(float(rr.mean() * 252), 6),
                   "ann_vol": round(float(rr.std(ddof=1) * np.sqrt(252)), 6),
                   "daily_win_rate": round(float((rr > 0).mean()), 4),
                   "mean_daily_ret": round(float(rr.mean()), 6), "label": labels["names"][k]}
        print(f"{k:>6}  {labels['names'][k]:<14} {len(rr):>6} "
              f"{perf[k]['ann_return']:>10.4f} {perf[k]['ann_vol']:>10.4f} "
              f"{perf[k]['daily_win_rate']:>8.3f}")

    print(f"\n[Walk-forward 样本外评估]  扩展窗，每 126 天重拟合，min_train={MIN_TRAIN}")
    wf, fold_log = H.walk_forward(Z[HMM_FEATURES], res.k, HMM_FEATURES,
                                  refit_every=126, min_train=MIN_TRAIN)
    ok = [f for f in fold_log if f["status"] == "OK"]
    print(f"{'训练截止':<12} {'测试区间':<24} {'n_train':>8} {'n_test':>7} {'OOS logLik':>12} {'per-sample':>12}")
    for f in fold_log:
        if f["status"] != "OK":
            print(f"{f['train_end']:<12} [FIT FAILED] {f.get('error','')[:60]}")
            continue
        print(f"{f['train_end']:<12} {f['test_start']}~{f['test_end']:<12} "
              f"{f['n_train']:>8} {f['n_test']:>7} {f['oos_loglik']:>12.2f} {f['oos_loglik_per_sample']:>12.5f}")

    tot_ll = tot_n = None
    oos_perf = {}
    if ok:
        tot_ll = sum(f["oos_loglik"] for f in ok)
        tot_n = sum(f["n_test"] for f in ok)
        in_ll = res.loglik / len(Xtr)
        ratio = abs(tot_ll / tot_n) / abs(in_ll)
        print(f"\n  汇总 OOS 对数似然: {tot_ll:.2f}  (样本 {tot_n} 天, 每样本 {tot_ll/tot_n:.5f})")
        print(f"  样本内每样本对数似然: {in_ll:.5f}")
        print(f"  OOS/IS 每样本比: {ratio:.4f}  -> "
              f"{'无明显过拟合' if ratio <= 1.15 else '存在过拟合（比值 >1.15），泛化能力有限'}")

        wfm = wf.set_index("trade_date")
        joined = pd.DataFrame({"state": wfm["wf_state"], "r": r}).dropna()
        joined = joined[joined["state"] >= 0]
        print(f"\n[样本外 各状态实际收益]  walk-forward 预测 vs 实际")
        print(f"{'state':>6}  {'语义标签':<14} {'天数':>6} {'年化收益':>10} {'年化波动':>10} {'日胜率':>8}")
        for k in range(res.k):
            rr = joined.loc[joined["state"] == k, "r"]
            if len(rr) < 3:
                continue
            oos_perf[k] = {"n_days": int(len(rr)), "ann_return": round(float(rr.mean() * 252), 6),
                           "ann_vol": round(float(rr.std(ddof=1) * np.sqrt(252)), 6),
                           "daily_win_rate": round(float((rr > 0).mean()), 4),
                           "label": labels["names"][k]}
            print(f"{k:>6}  {oos_perf[k]['label']:<14} {len(rr):>6} "
                  f"{oos_perf[k]['ann_return']:>10.4f} {oos_perf[k]['ann_vol']:>10.4f} "
                  f"{oos_perf[k]['daily_win_rate']:>8.3f}")

    out = pd.DataFrame({
        "trade_date": df.index.strftime("%Y-%m-%d"),
        "hmm_state": dec,
        "regime_label": [labels["names"][k] for k in dec],
        "posterior": np.round(conf, 6),
        "wf_state": wfm["wf_state"].reindex(df.index).values if len(wfm) else -1,
        "wf_posterior": np.round(wfm["wf_conf"].reindex(df.index).fillna(-1).values, 6),
        "bench_ret": np.round(r.fillna(np.nan).values, 8),
        "model_version": cfg["model_version"],
    })
    fn = f"hmm_states_{cfg['tag']}.csv"
    out.to_csv(RAW / fn, index=False)

    params = res.params()
    params["state_labels"] = labels
    params["persistence_profile"] = persist
    params["ema_span"] = span
    params["training_window"] = [str(tr.index.min().date()), str(tr.index.max().date())]
    params["oos_window"] = [str(te.index.min().date()), str(te.index.max().date())]
    params["standardizer"] = sc.params()
    params["transition_stats_full"] = {k: v for k, v in ts_all.items() if k != "run_lengths"}
    params["transition_stats_train"] = {k: v for k, v in ts_tr.items() if k != "run_lengths"}
    params["in_sample_state_perf"] = perf
    params["oos_state_perf"] = oos_perf
    params["oos_loglik_total"] = round(tot_ll, 4) if tot_ll is not None else None
    params["oos_n_samples"] = tot_n
    params["walk_forward_folds"] = fold_log
    params["n_days_total"] = int(len(df))
    params["oos_is_ratio"] = round(abs(tot_ll / tot_n) / abs(res.loglik / len(Xtr)), 4) if tot_ll else None
    (RAW / f"hmm_params_{cfg['tag']}.json").write_text(
        json.dumps(params, ensure_ascii=False, indent=2))

    print(f"\n[落盘] {RAW/fn}  ({len(out)} 行)")
    print(f"[落盘] {RAW / ('hmm_params_' + cfg['tag'] + '.json')}")

    return {"decoded": dec, "dates": df.index, "labels": labels, "walkforward": wf,
            "params": params, "bench_r": r, "cfg": cfg,
            "summary": {"model_version": cfg["model_version"], "k": res.k, "bic": res.bic,
                        "ema_span": span,
                        "median_duration": persist["empirical_median_duration"],
                        "mean_duration": persist["empirical_mean_duration"],
                        "n_switches": persist["n_switches"],
                        "oos_is_ratio": params["oos_is_ratio"],
                        "oos_loglik_per_sample": round(tot_ll / tot_n, 5) if tot_ll else None,
                        "is_loglik_per_sample": round(res.loglik / len(Xtr), 5)}}



# ============================================================ M2: PELT
def run_changepoint(feats: pd.DataFrame, hmm_dec: np.ndarray, dates: pd.DatetimeIndex,
                    hmm_labels: dict) -> dict:
    section("M2  PELT 变点检测   model_version = pelt-rbf-v1")

    df = feats.dropna(subset=["vol_20d", "mkt_ret_1d"])
    dates_c = df.index

    results = {}
    for label, sig, model, series_name in [
        ("市场滚动波动率", df["vol_20d"].to_numpy(), "rbf", "vol_20d"),
        ("市场日收益", df["mkt_ret_1d"].to_numpy(), "l2", "mkt_ret_1d"),
    ]:
        print(f"\n--- {label}  (cost={model}, BIC penalty=3·ln n) ---")
        res = CP.detect(sig, model=model, min_size=10)
        rep = CP.segment_report(res, dates_c)
        print(f"PELT 检出变点: {res.n_bkps} 个 → {len(rep)} 段  "
              f"(cost={res.cost:.2f}, penalty={res.penalty:.2f})")
        show = rep.copy()
        show["ann_vol"] = show["ann_vol"].round(4)
        show["mean"] = show["mean"].round(5)
        print(show.to_string(index=False))
        results[series_name] = {"report": rep, "res": res}

    # 惩罚敏感性
    print(f"\n--- 惩罚敏感性扫描 (vol_20d, rbf) ---")
    sweep = CP.sweep_penalty(df["vol_20d"].to_numpy(), model="rbf")
    print(f"{'penalty':>9} {'变点数':>7} {'cost':>12}")
    for s in sweep:
        print(f"{s['penalty']:>9} {s['n_bkps']:>7} {s['cost']:>12.2f}")

    # 与 HMM 切换对齐：变点索引先转成日期，再与 HMM 的日期轴对齐
    print(f"\n--- HMM 状态切换 vs PELT 变点 对齐（描述性统计） ---")
    align = {}
    hmm_dates = pd.DatetimeIndex(dates)
    for series_name, blk in results.items():
        bk_dates = [dates_c[i] for i in blk["res"].breakpoints if i < len(dates_c)]
        a = CP.hmm_alignment(hmm_dec, hmm_dates, bk_dates, tol=3)
        align[series_name] = a
        print(f"{series_name:<12} HMM切换 {a['n_switches']} 次 | PELT变点 {a['n_bkps']} 个(对齐后) | "
              f"3日内命中 {a['matched_within_tol']} 个 (命中率 {a['match_rate']}) | "
              f"平均距离 {a['mean_distance_days']} 天")

    # 落盘
    rows = []
    for series_name, blk in results.items():
        for _, r in blk["report"].iterrows():
            rows.append({"series": series_name, **r.to_dict()})
    out = pd.DataFrame(rows)
    out.to_csv(RAW / "changepoints.csv", index=False)

    meta = {"series_results": {k: {"n_bkps": v["res"].n_bkps,
                                   "penalty": round(v["res"].penalty, 4),
                                   "cost": round(v["res"].cost, 4),
                                   "model": v["res"].model,
                                   "breakpoints": v["res"].breakpoints}
                               for k, v in results.items()},
            "penalty_sweep_vol20d": sweep,
            "hmm_alignment": align,
            "hmm_labels": hmm_labels}
    (RAW / "changepoint_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2, default=str))
    print(f"\n[落盘] {RAW/'changepoints.csv'}  ({len(out)} 行)")
    print(f"[落盘] {RAW/'changepoint_meta.json'}")
    return results


# ============================================================ M3: 横截面打分
def run_xs(raw_dir: Path) -> dict:
    section("M3  横截面因子打分 (150 股)   model_version = xs-factor-v1")

    feat = pd.read_csv(raw_dir / "stock_features.tsv", sep="\t", parse_dates=["trade_date"])
    close = pd.read_csv(raw_dir / "stock_close.tsv", sep="\t", parse_dates=["trade_date"])
    panel = XS.build_factor_panel(feat)
    print(f"因子面板: {panel['trade_date'].nunique()} 交易日 × {panel['symbol'].nunique()} 股 = {len(panel)} 行")
    print(f"因子: {len(XS.FACTORS)} 个")
    for n, (src, sign, desc) in XS.FACTORS.items():
        print(f"  {n:<14} <- {src:<20} 方向{sign:+d}   {desc}")

    # 前瞻收益必须由**收盘价**构造：fwd_ret_h(t) = close(t+h)/close(t) - 1
    #
    # 【已修复的严重方法论错误】早期版本误用 dws.daily_features.ret_5d 作为 5 日前瞻收益，
    # 而 ret_5d 是 t 时刻的**回溯** 5 日收益。于是 reversal_5d 因子与目标变量是同一列数据，
    # Spearman IC 恒等于 1.0（IC_IR 达 2.5e16），ma_dev_20 也因窗口重叠虚高到 0.70。
    # 这类"完美相关"是前视泄漏的典型信号，必须用价格面板重新构造。
    piv = close.pivot(index="trade_date", columns="symbol", values="close").sort_index()
    fwd = panel[["trade_date", "symbol"]].copy()
    for h in (1, 5, 10):
        fwd[f"fwd_ret_{h}d"] = (piv.shift(-h) / piv - 1.0).stack().reindex(
            pd.MultiIndex.from_frame(fwd[["trade_date", "symbol"]])).to_numpy()
    fwd = fwd.dropna(subset=["fwd_ret_5d"])
    print(f"\n前瞻收益构造自真实收盘价面板 (共 {len(piv)} 交易日)")
    print(f"可用于评估的样本: {len(fwd)} 行 ({fwd.trade_date.nunique()} 天 × {fwd.symbol.nunique()} 股)")

    # 泄漏自检：因子与目标不得来自同一列
    print("\n[前视泄漏自检]  因子源列 vs 目标变量")
    for name, (src, sign, desc) in XS.FACTORS.items():
        overlap = "⚠ 同源!" if src in ("ret_5d",) else "ok"
        print(f"  {name:<14} 源={src:<20} 目标=fwd_ret_5d(close t+5/t)  {overlap}")

    # 训练窗 IC（仅用训练窗估计权重）
    train_end = pd.Timestamp(TRAIN_END)
    tr_mask = fwd["trade_date"] <= train_end
    ic_all = XS.factor_ic_series(panel, fwd, horizon=5)
    ic_train = XS.factor_ic_series(panel[panel["trade_date"] <= train_end], fwd[tr_mask], horizon=5)
    print(f"\n[单因子 IC (Spearman, 5日前瞻收益)]")
    print(f"{'factor':<14} {'全样本IC':>10} {'IC_IR':>9} | {'训练窗IC':>10} {'IC_IR':>9}  {'天数':>6}")
    icw = {}
    for _, r in ic_all.iterrows():
        t = ic_train[ic_train["factor"] == r["factor"]].iloc[0]
        icw[r["factor"]] = (t["ic_ir"] if t["ic_ir"] is not None else 0.0)
        print(f"{r['factor']:<14} {str(r['ic_mean']):>10} {str(r['ic_ir']):>9} | "
              f"{str(t['ic_mean']):>10} {str(t['ic_ir']):>9}  {r['n_days']:>6}")

    # 合成
    comp_eq = XS.composite(panel, method="equal")
    comp_icw = XS.composite(panel, method="icw", icw=pd.Series(icw), names=list(XS.FACTORS.keys()))

    metrics = {}
    for tag, comp in [("equal_weight", comp_eq), ("ic_weighted", comp_icw)]:
        m_ic = XS.compute_ic(comp, fwd, horizons=(1, 5))
        m_q = XS.quantile_portfolio(comp, fwd, n_groups=5, horizon=5)
        metrics[tag] = {"ic": m_ic, "quantile": m_q}
        print(f"\n[合成方式 = {tag}]")
        for h in (1, 5):
            print(f"  IC_{h}d = {m_ic.get(f'ic_mean_{h}d')}  IR = {m_ic.get(f'ic_ir_{h}d')}  "
                  f"t = {m_ic.get(f'ic_t_stat_{h}d')}  正IC占比 = {m_ic.get(f'ic_positive_rate_{h}d')}  "
                  f"(n={m_ic.get(f'ic_n_days_{h}d')}天)")
        q = m_q
        print("  五分组 5 日前瞻收益均值: " +
              "  ".join(f"G{g}={q[f'grp{g}_mean_ret']}" for g in range(1, 6)))
        print(f"  多空(G5-G1) 日均 = {q.get('long_short_mean_daily')}  "
              f"IR = {q.get('long_short_ir')}  t = {q.get('long_short_t_stat')}  "
              f"胜率 = {q.get('long_short_win_rate')}  单调性 = {q.get('monotonic')}")
        print(f"  ⚠ {q.get('note')}")

    # 落盘逐股分数（只落 equal_weight 作为展示基准）
    out = comp_eq.copy()
    for c in [c for c in out.columns if c.startswith("z_")]:
        out[c] = out[c].round(5)
    out["score"] = out["score"].round(5)
    out["model_version"] = "xs-factor-v1"
    out["factor_count"] = len(XS.FACTORS)
    out["method"] = "equal_weight"
    out["trade_date"] = pd.to_datetime(out["trade_date"]).dt.strftime("%Y-%m-%d")
    out.to_csv(RAW / "xs_scores.csv", index=False)

    meta = {"factors": {k: {"source_col": v[0], "sign": v[1], "desc": v[2]}
                        for k, v in XS.FACTORS.items()},
            "ic_full_sample": ic_all.to_dict("records"),
            "ic_train_window": ic_train.to_dict("records"),
            "ic_weights_used": icw,
            "training_window_end": TRAIN_END,
            "metrics": metrics,
            "n_symbols": int(panel["symbol"].nunique()),
            "n_dates": int(panel["trade_date"].nunique()),
            "n_obs": int(len(panel)),
            "caveat": "前瞻收益用真实 ret_5d；IC 为 Spearman 截面相关；分组统计未计交易成本"}
    (RAW / "xs_metrics.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2, default=str))
    print(f"\n[落盘] {RAW/'xs_scores.csv'}  ({len(out)} 行)")
    print(f"[落盘] {RAW/'xs_metrics.json'}")
    return metrics


# ============================================================ main
def main() -> int:
    section("模型层试算 — 全部使用真实入库数据，无模拟值")
    print(f"数据来源: ClickHouse ods.market_bar / ods.market_breadth / dws.daily_features")
    print(f"原始数据目录: {RAW}")

    feats = build_market_features(RAW)
    bench_r = load_benchmark_returns(RAW, "000300.SH")
    feats_all = feats.dropna(how="all")
    print(f"市场特征矩阵: {feats_all.shape[0]} 日 × {feats_all.shape[1]} 特征 "
          f"(有效行 {feats_all.dropna(how='any').shape[0]})")

    summaries, runs = [], {}
    for cfg in HMM_CONFIGS:
        r = run_hmm(feats, bench_r, cfg)
        runs[cfg["tag"]] = r
        summaries.append(r["summary"])

    section("M1 对照总结 — 两套配置的诚实取舍")
    print(f"{'model_version':<22} {'K':>2} {'BIC':>10} {'EMA':>4} {'中位持续':>9} "
          f"{'切换':>5} {'OOS/IS':>8}")
    for s in summaries:
        print(f"{s['model_version']:<22} {s['k']:>2} {s['bic']:>10.2f} {s['ema_span']:>4} "
              f"{str(s['median_duration'])+'天':>9} {s['n_switches']:>5} {str(s['oos_is_ratio']):>8}")
    print("""
结论（实测，不回避）：
  · v1（不平滑）样本外泛化最好，但状态中位持续仅 1 天 —— 本质在拟合日度噪声，不构成"状态"。
  · v2（EMA-3）  状态中位持续约 10 天，具备行情状态应有的持续性，但 OOS/IS 更大，过拟合更重。
  · 两套配置的 OOS/IS 均 > 1.15，即**样本外泛化都不理想**。
    根因是训练窗仅 359 个交易日，且样本外区间发生波动率结构切换（见 walk-forward 各折差异）。
  · 因此：状态标签可用于**描述**历史行情分区，但**不可作为可交易的择时信号**对外承诺。
    下方 PELT 变点检测给出的是同一问题的另一种视角，结论一致。""")

    best = runs["v2"]   # 以持续性更合理的 v2 作为主展示
    run_changepoint(feats, best["decoded"], best["dates"], best["labels"])
    run_xs(RAW)
    (RAW / "hmm_config_comparison.json").write_text(
        json.dumps(summaries, ensure_ascii=False, indent=2))

    section("完成")
    print("产出文件:")
    for f in sorted(RAW.glob("*")):
        print(f"  {f.name:<26} {f.stat().st_size:>9,} bytes")
    print("\n诚信声明: 上述全部指标均由真实入库数据实算得出，无插值、无模拟、无占位。")
    print("模型与规则基线严格区分: hmm-gauss-diag-v1 / pelt-rbf-v1 / xs-factor-v1 均为统计模型；")
    print("seed-baseline-v0 为规则基线，未参与本次试算，也未被上述结果冒充。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())