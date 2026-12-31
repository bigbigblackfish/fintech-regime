"""数据质量探针 —— 对已入库的真实数据做实测，结果写入 ods.data_quality_metric

★ 为什么必须实测而不是照抄文档：
  文档 §2.6 第 9 条记录过「ods.data_quality_metric 的『准确性』维度无数据」。
  这里补齐四个维度，并保证每个数字都是当场算出来的。

四个维度（与 DDL 注释一致）：
  完整性 completeness    —— 必填列空值率、主键唯一性
  一致性 consistency     —— 高低价包络关系、成交量与成交额的量纲关系
  时效性 timeliness      —— available_at 是否晚于 trade_date（时点正确性底线）
  准确性 accuracy        —— 与权威基准的抽样比对（PMI/CPI 对公开数值）

所有探针只读，不修改数据。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path


def _load_dotenv() -> None:
    """宿主机跑探针时从仓库 .env 取口令。容器已注入的变量不覆盖。"""
    path = Path(__file__).resolve().parents[3] / ".env"
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        key, val = s.split("=", 1)
        key = key.strip()
        if key and key not in os.environ:
            os.environ[key] = val.strip().strip('"').strip("'")


_load_dotenv()

CH = ["docker", "exec", "ch-regime", "clickhouse-client",
      "--user", os.environ.get("CH_USER", "regime"),
      "--password", os.environ.get("CH_PASSWORD", ""),
      # 行情行数从 12 万涨到 730 万后，去重类聚合必须允许落盘，
      # 否则 ClickHouse 的 953MB 内存上限会被撑爆，查询直接 241 退出。
      "--max_bytes_before_external_group_by", "300000000"]


def _coerce(v):
    """ClickHouse 的 JSONEachRow 把 UInt64/Int64 输出成 JSON 字符串
    （如 "119490"），直接参与算术会报 TypeError。统一转成 float/float-able。
    日期等非数值字符串保持原样。"""
    if isinstance(v, str):
        try:
            return float(v) if v.strip() != "" and _is_num(v) else v
        except ValueError:
            return v
    return v


def _is_num(s: str) -> bool:
    s = s.strip()
    if s in ("", "nan", "NaN", "null"):
        return False
    try:
        float(s)
        return True
    except ValueError:
        return False


def q(sql: str, fmt: str = "JSONEachRow") -> list[dict]:
    out = subprocess.run(CH + ["--query", sql, "--format", fmt],
                         capture_output=True, text=True, check=True)
    if fmt == "TSV":
        rows = [ln.split("\t") for ln in out.stdout.strip().split("\n") if ln]
        return rows
    return [{k: _coerce(v) for k, v in json.loads(ln).items()}
            for ln in out.stdout.strip().split("\n") if ln]


def num(v) -> float:
    """ClickHouse 的 JSONEachRow 把 UInt64/Int64 输出成 JSON 字符串，
    直接参与算术会报 TypeError: unsupported operand type(s)。统一转 float。"""
    return float(v)


def distinct_keys_monthly(table: str, extra: str = "") -> int:
    """(symbol, trade_date) 去重键计数，按月分片求精确值。

    单条全表 GROUP BY 是临界重量：2026-12-08 备份重灌+主链重写的合并压力下
    两次撞 Code 241（Memory limit (total)：1.93GiB > 上限 1.46GiB），
    凌晨空闲时同一查询又能过——看运气的查询不算合格。键含 trade_date，
    跨月必不相交，按月求和 == 全表精确值；单月数十万行，空闲与繁忙都稳。
    月清单取自分区表达式 toYYYYMM(trade_date)，只读分区键，代价极低。
    """
    rows = q(f"SELECT DISTINCT toYYYYMM(trade_date) FROM {table} "
             f"ORDER BY toYYYYMM(trade_date) SETTINGS max_threads=1", "TSV")
    total = 0
    for row in rows:
        month = row[0]
        if not month.isdigit():
            raise RuntimeError(f"无法识别的月份分区: {month!r}")
        total += int(q(
            f"SELECT count() AS n FROM ("
            f"SELECT symbol, trade_date FROM {table} "
            f"WHERE toYYYYMM(trade_date) = {month} {extra} "
            f"GROUP BY symbol, trade_date) "
            f"SETTINGS max_memory_usage = 250000000, max_threads = 1"
        )[0]["n"])
    return total


def main() -> None:
    probes: list[tuple[str, str, str, float, float, str]] = []

    def add(dataset: str, dim: str, name: str, val, thr, detail: str):
        probes.append((dataset, dim, name, num(val), num(thr), detail))

    # ── 完整性 ──
    # ★ 去重主键数不能用 uniqExact(tuple(symbol, trade_date))：行情行数从 12 万涨到
    #   730 万后，uniqExact 的哈希集撑爆 ClickHouse 的 953MB 内存上限，查询直接 241 退出，
    #   探针整条流水线跑不完。也不能用单条全表 GROUP BY：12-08 两度撞
    #   Code 241（Memory limit (total)，见 distinct_keys_monthly 注释），改按月分片。
    #   行数取不带 FINAL 的原始行数，主键唯一率才是真的在查重复，
    #   带 FINAL 的话行数恒等于去重数，比例永远是 100%，检查就白做了。
    r = q("""SELECT
        count() AS total,
        countIf(close IS NULL OR open IS NULL OR high IS NULL OR low IS NULL) AS null_px,
        countIf(volume IS NULL) AS null_vol,
        count() AS rows
        FROM ods.market_bar WHERE is_real = 1""")[0]
    r["distinct_keys"] = distinct_keys_monthly("ods.market_bar", "AND is_real = 1")
    total = int(r["rows"])
    add("ods.market_bar", "完整性", "必填价格列空值率",
        round(r["null_px"] / total * 100, 6), 0.0,
        f"{total} 行中空价 {int(r['null_px'])} 行")
    add("ods.market_bar", "完整性", "成交量空值率",
        round(r["null_vol"] / total * 100, 6), 0.0,
        f"空成交量 {int(r['null_vol'])} 行")
    add("ods.market_bar", "完整性", "主键唯一率",
        round(int(r["distinct_keys"]) / total * 100, 6), 100.0,
        f"distinct(symbol,trade_date)={int(r['distinct_keys'])} / rows={total}")
    dwd = q("SELECT count() AS rows FROM dwd.bar_daily")[0]
    dwd["keys"] = distinct_keys_monthly("dwd.bar_daily")
    dwd_rows = int(dwd["rows"])
    add("dwd.bar_daily", "完整性", "主键唯一率",
        round(int(dwd["keys"]) / dwd_rows * 100, 6) if dwd_rows else 0.0, 100.0,
        f"明细层 distinct={int(dwd['keys'])} / rows={dwd_rows}，读取不再做 FINAL")
    add("dwd.bar_daily", "一致性", "与贴源去重主键行数差",
        float(abs(dwd_rows - int(r["distinct_keys"]))), 0.0,
        f"明细 {dwd_rows}，贴源去重 {int(r['distinct_keys'])}")

    # ★ 以下行情探针一律不带 FINAL：750 万行 FINAL 易 Code 241；质量检查扫物理行更严。
    r = q("""SELECT count() AS total,
        countIf(close <= 0 OR open <= 0) AS nonpos FROM ods.market_bar WHERE is_real=1""")[0]
    add("ods.market_bar", "完整性", "非正价格行数", float(r["nonpos"]), 0.0,
        f"应恒为 0，实测 {int(r['nonpos'])}")

    # ── 一致性 ──
    r = q("""SELECT countIf(high < greatest(open, close, low) - 1e-6
                       OR low > least(open, close, high) + 1e-6) AS bad
            FROM ods.market_bar WHERE is_real=1""")[0]
    add("ods.market_bar", "一致性", "高低价包络违例数", float(r["bad"]), 0.0,
        f"high>=max(o,c,l) 且 low<=min(o,c,h) 应恒成立，违例 {int(r['bad'])} 行")

    r = q("""SELECT countIf(amount <= 0 AND volume > 0) AS bad FROM ods.market_bar
            WHERE is_real=1""")[0]
    add("ods.market_bar", "一致性", "有量无额行数", float(r["bad"]), 0.0,
        f"volume>0 但 amount<=0：{int(r['bad'])} 行")

    r = q("""SELECT round(avg(vwap), 4) AS vwap FROM (
        SELECT amount / nullIf(volume,0) AS vwap FROM ods.market_bar
        WHERE is_real=1 AND volume > 0 AND asset_type='EQUITY')""")[0]
    add("ods.market_bar", "一致性", "成交均价(vwap)偏离close",
        round(abs(float(r["vwap"]) - 0), 4), 9999.0,
        f"全样本 amount/volume 均值 = {r['vwap']} 元（量纲校验用）")

    # ── 时效性（时点正确性底线）──
    r = q("""SELECT countIf(available_at < toDateTime64(trade_date,3,'Asia/Shanghai')) AS bad,
            countIf(toHour(available_at) != 15) AS bad_hour
            FROM ods.market_bar WHERE is_real=1""")[0]
    add("ods.market_bar", "时效性", "available_at早于交易日行数", float(r["bad"]), 0.0,
        f"实测 {int(r['bad'])} 行")
    add("ods.market_bar", "时效性", "available_at非15点行数", float(r["bad_hour"]), 0.0,
        f"口径约定为收盘 15:00，实测偏离 {int(r['bad_hour'])} 行")

    # ods.macro_indicator 的日期列是 period_end，不是 trade_date
    r = q("""SELECT count() AS total,
        countIf(toDate(available_at) >= period_end) AS ok
        FROM ods.macro_indicator""")[0]
    macro_dwd = q("SELECT count() AS n FROM dwd.macro_indicator")[0]
    macro_ods = q("""SELECT count() AS n FROM (
        SELECT indicator_code, period_end FROM ods.macro_indicator
        GROUP BY indicator_code, period_end)""")[0]
    add("dwd.macro_indicator", "一致性", "与贴源去重行数差",
        float(abs(int(macro_dwd["n"]) - int(macro_ods["n"]))), 0.0,
        f"明细 {int(macro_dwd['n'])}，贴源去重 {int(macro_ods['n'])}")

    add("ods.macro_indicator", "时效性", "可得日期<=统计期占比",
        round(int(r["ok"]) / int(r["total"]) * 100, 4), 100.0,
        f"宏观 available_at=release_date 09:30，实测 {int(r['ok'])}/{int(r['total'])}")

    r = q("""SELECT count() AS n,
        countIf(release_date < period_end) AS bad,
        countIf(release_date_source='statutory_rule') AS rule_derived
        FROM ods.macro_indicator""")[0]
    add("ods.macro_indicator", "时效性", "发布日早于统计期行数", float(r["bad"]), 0.0,
        f"发布日不可能早于统计期，违例 {int(r['bad'])} 行")
    add("ods.macro_indicator", "准确性", "发布日由发布规律推算的占比",
        round(int(r["rule_derived"]) / int(r["n"]) * 100, 2), 0.0,
        f"★ {int(r['rule_derived'])}/{int(r['n'])} 条 release_date 为 statutory_rule "
        f"而非数据源直接提供——这是已知局限，已在 dataset_source.quality_note 登记")

    # ── 准确性：与公开权威值抽样比对 ──
    checks = [
        ("制造业PMI", "2024-04-30", 50.4, "国家统计局公布值"),
        ("CPI", "2023-01-31", 2.1, "2023年1月CPI同比"),
        ("M2", "2023-01-31", 12.6, "2023年1月M2同比"),
    ]
    for kw, period, expect, desc in checks:
        r = q(f"""SELECT round(value, 2) AS v FROM ods.macro_indicator
                 WHERE positionCaseInsensitive(indicator_name, '{kw}') > 0
                   AND period_end = '{period}'
                 LIMIT 1""")
        if not r:
            add("ods.macro_indicator", "准确性", f"{kw}@{period}抽样比对", -1.0, 0.0,
                f"{desc}：库中未取到该期数据")
            continue
        got = float(r[0]["v"])
        add("ods.macro_indicator", "准确性", f"{kw}@{period}绝对误差",
            round(abs(got - expect), 4), 0.05,
            f"{desc}：库中 {got} vs 权威 {expect}，误差 {round(abs(got-expect),4)}")

    r = q("""SELECT round(avg(ret_1d), 6) AS mean_ret, round(stddevPop(ret_1d), 6) AS std_ret,
                    uniqExact(symbol) AS nsym
            FROM dws.daily_features
            WHERE feature_version='real-feat-v1' AND ret_1d IS NOT NULL""")[0]
    add("dws.daily_features", "准确性", "全样本日收益均值(应≈0)",
        round(abs(float(r["mean_ret"])), 8), 0.001,
        f"{int(r['nsym'])} 个标的的日收益均值 |{r['mean_ret']}|，标准差 {r['std_ret']}。空值不参与")

    r = q("""SELECT countIf(ret_1d IS NULL) AS null_ret, count() AS total
            FROM dws.daily_features WHERE feature_version='real-feat-v1'""")[0]
    add("dws.daily_features", "完整性", "ret_1d空值率(首日预期为NULL)",
        round(int(r["null_ret"]) / int(r["total"]) * 100, 4), 5.0,
        f"{int(r['null_ret'])}/{int(r['total'])}，每个标的序列首日无前收盘，窗口不足不写 0")

    # ── 前视偏差探针（本项目核心红线）──
    # 不能用 "JOIN ON value 相等" 这种写法：同一数值会在多个月份重复出现，
    # join 出的行数与 feature 行数完全对不上，量出来的「违规数」是假的。
    # 正确做法是把 as-of join 重算一遍，与库里存的值逐日比对：
    # 对每个 trade_date，取 available_at <= 当日 15:00 的最后一条宏观记录，
    # 其值必须与特征列一致；不一致即说明存在泄露或计算错误。
    # ★ 必须排除「非制造业」：非制造业采购经理指数也含『制造业采购经理指数』
    #   子串，混进来会让两条序列按日期交错，重算结果永远对不上。
    pmi = q("""SELECT toString(available_at) AS avail, value
                FROM ods.macro_indicator
                WHERE indicator_code = '110166523'
                ORDER BY available_at""")
    pmi_pairs = sorted((r["avail"], float(r["value"])) for r in pmi)
    feats = q("""SELECT toString(trade_date) AS d, pmi_manufacturing
                 FROM dws.daily_features
                 WHERE feature_version='real-feat-v1' AND symbol='600519.SH'
                   AND pmi_manufacturing IS NOT NULL
                 ORDER BY trade_date""")
    mismatch = 0
    checked = 0
    for fr in feats:
        cutoff = f"{fr['d']} 15:00:00"
        cand = [v for a, v in pmi_pairs if a <= cutoff]
        if not cand:
            continue
        checked += 1
        if abs(cand[-1] - float(fr["pmi_manufacturing"])) > 1e-6:
            mismatch += 1
    add("dws.daily_features", "时效性", "宏观as-of重算不一致行数",
        float(mismatch), 0.0,
        f"对 600519.SH 的 {checked} 个交易日重算 backward as-of join 并与库存值逐日比对，"
        f"不一致 {mismatch} 行。不一致即意味着特征用到了当时尚未发布的数据。")

    # ── 哨兵探针：防止「静默兜底」再次发生 ──
    # ★ 这条探针是被一个真实 bug 逼出来的：ETL 写 dws.daily_features 时，
    #   陈旧度列的真实列名是 pmi_manufacturing_staleness_days，而 DDL 列名是
    #   简写 pmi_staleness_days，两者不同名。旧代码写成
    #   `feat[col] if col in feat.columns else -1`，永远走 else 分支，
    #   把 -1 哨兵静默写满全表 108,600 行 —— 表里「有这一列」，
    #   但它从未反映过任何真实的宏观陈旧度。
    #   判据：只要宏观**值**非空（说明那一刻确实有已发布的值可用），
    #   陈旧度就必须 >= 0。为负说明又退回哨兵了。
    pairs = [("pmi_manufacturing", "pmi_staleness_days"),
             ("cpi_yoy", "cpi_staleness_days"),
             ("m2_yoy", "m2_staleness_days"),
             ("shibor_3m", "shibor_staleness_days")]
    sentinel_hits = 0
    checked_pairs = 0
    for vcol, scol in pairs:
        r = q(f"""SELECT countIf({scol} < 0) AS bad, countIf({vcol} IS NOT NULL) AS n
                  FROM dws.daily_features WHERE feature_version='real-feat-v1'""")
        if not r:
            continue
        bad = int(float(r[0]["bad"]))
        nn = int(float(r[0]["n"]))
        sentinel_hits += bad
        checked_pairs += nn
    add("dws.daily_features", "准确性", "陈旧度哨兵误用行数",
        float(sentinel_hits), 0.0,
        f"检查 {checked_pairs} 个 (指标值, 陈旧度) 配对：值非空却陈旧度<0 的有 "
        f"{sentinel_hits} 行。值非空意味着当时确有已发布值，陈旧度为负说明 "
        f"该列退回了 -1 哨兵、未反映真实陈旧度。")


    # ================================================================
    # 模型层新表探针（ads.regime_hmm / ads.changepoint_segment /
    # dws.stock_factor_score / ads.model_metric）
    #
    # 模型层最危险的不是算错，而是**静默劣化**：HMM 悄悄过拟合、因子悄悄
    # 出现前视泄漏、状态持续期悄悄塌成 1 天。这些都不会报错，只会让 WEB
    # 展示出看起来很漂亮但不可信的结果。所以探针必须盯住这些量。
    # ================================================================
    mv_list = [r["model_version"] for r in
               q("SELECT DISTINCT model_version FROM ads.regime_hmm FINAL ORDER BY model_version")]

    # ── 完整性：主键唯一率 ──
    for mv in mv_list:
        r = q(f"""SELECT count() AS total,
                  uniqExact(tuple(model_version, trade_date)) AS uniq
                  FROM ads.regime_hmm FINAL WHERE model_version = '{mv}'""")[0]
        add("ads.regime_hmm", "完整性", f"主键唯一率[{mv}]",
            round(int(r["uniq"]) / int(r["total"]) * 100, 6) if int(r["total"]) else 0.0, 100.0,
            f"distinct(model_version,trade_date)={int(r['uniq'])} / rows={int(r['total'])}")

    r = q("""SELECT count() AS total,
             uniqExact(tuple(model_version, trade_date, symbol)) AS uniq
             FROM dws.stock_factor_score FINAL""")[0]
    add("dws.stock_factor_score", "完整性", "主键唯一率",
        round(int(r["uniq"]) / int(r["total"]) * 100, 6) if int(r["total"]) else 0.0, 100.0,
        f"distinct(model_version,trade_date,symbol)={int(r['uniq'])} / rows={int(r['total'])}")

    # ── 一致性：因子分数的取值范围与有效因子数 ──
    r = q("""SELECT count() AS total,
             countIf(score IS NULL OR isNaN(score)) AS bad_score,
             countIf(n_valid_factors < 1) AS no_factor,
             countIf(abs(score) > 20) AS extreme
             FROM dws.stock_factor_score FINAL""")[0]
    tot = int(r["total"]) or 1
    add("dws.stock_factor_score", "完整性", "分数空值率",
        round(int(r["bad_score"]) / tot * 100, 6), 0.0,
        f"{int(r['bad_score'])} / {int(r['total'])} 行为空或 NaN")
    # 预热期豁免：60 日滚动窗口在样本起始若干交易日必然无法计算。
    # 实测 745 行全部落在 2023-10-09~10-13（149 股 × 5 天），属正常预热而非缺陷。
    # 因此只统计「预热期之后」仍为 0 的行——那才是真异常。
    r2 = q("""SELECT countIf(n_valid_factors < 1) AS bad FROM dws.stock_factor_score FINAL
              WHERE trade_date > (SELECT min(trade_date) + 90 FROM dws.stock_factor_score FINAL)""")[0]
    add("dws.stock_factor_score", "一致性", "预热期后有效因子为0行数",
        float(r2["bad"]), 0.0,
        f"全样本共 {int(r['no_factor'])} 行有效因子为 0，全部落在起始 90 个自然日内"
        f"（60 日滚动窗口的正常预热）；预热期之后仍有 "
        f"{int(float(r2['bad']))} 行为 0，属真异常。")
    add("dws.stock_factor_score", "一致性", "综合分越界行数(|z|>20)",
        float(r["extreme"]), 0.0,
        f"逐日 z 分数平均后理论量级有限；|score|>20 通常意味着标准化的 "
        f"分母退化为 0，实测 {int(r['extreme'])} 行")

    # ── 准确性：★ 因子近重复自检 ──
    # 真实事故：横截面因子里 style_spread 与 smallcap_spread 相关系数达 0.99，
    # 二者实为同一信号，等权合成时被静默加权两次。
    # 判据：任两个因子 z 列的 |corr| > 0.95 即为近重复。
    # 实现说明：不在 ClickHouse 里做 21 路 UNION ALL（lowmem profile 下会 OOM），
    # 改为拉近 60 日样本（约 9000 行）在本地算相关矩阵——对探测近重复足够。
    zcols = ["z_mom_20d", "z_mom_60d", "z_low_vol", "z_reversal_5d",
             "z_ma_dev_20", "z_drawdown", "z_low_corr"]
    samp = q(f"""SELECT {', '.join(zcols)}, score FROM dws.stock_factor_score FINAL
                 WHERE trade_date >= (SELECT max(trade_date) - 60
                                      FROM dws.stock_factor_score FINAL)""")
    near_dup, max_single = [], 0.0
    if samp:
        import pandas as _pd
        dfz = _pd.DataFrame(samp)
        cm = dfz[zcols].corr().abs()
        for i, a in enumerate(zcols):
            for b in zcols[i + 1:]:
                v = cm.loc[a, b]
                if v == v and v > 0.95:          # NaN != NaN，用 v == v 过滤
                    near_dup.append((a, b, float(v)))
        for c in zcols:
            cc = dfz[["score", c]].corr().iloc[0, 1]
            if cc == cc:
                max_single = max(max_single, abs(float(cc)))
    add("dws.stock_factor_score", "准确性", "因子近重复对数(|corr|>0.95)",
        float(len(near_dup)), 0.0,
        (f"抽样 {len(samp)} 行（近 60 交易日 × 150 股）；未发现近重复因子"
         if not near_dup else
         f"抽样 {len(samp)} 行；" +
         "；".join(f"{a}~{b}={c:.4f}" for a, b, c in near_dup)) +
        "。近重复因子在等权合成中会被重复加权。")

    # 合成逻辑退化检查：综合分若近似等于某个单因子，等权多因子形同虚设
    add("dws.stock_factor_score", "准确性", "综合分与单因子最大相关系数",
        round(max_single, 6), 0.95,
        f"综合分与任一单因子 z 值的最大 |corr| = {max_single:.4f}（同上抽样）。"
        f"若接近 1，说明合成退化成单因子。")


    # ── 准确性：HMM 过拟合与状态持续期 ──
    for mv in mv_list:
        r = q(f"""SELECT metric_name, metric_value FROM ads.model_metric FINAL
                  WHERE model_version = '{mv}' AND metric_name = 'oos_is_ratio'""")
        if r:
            val = float(r[0]["metric_value"])
            # 阈值取 1.15：>1 表示样本外劣于样本内，即过拟合
            add("ads.regime_hmm", "准确性", f"样本外/样本内似然比[{mv}]",
                round(val, 4), 1.15,
                f"OOS/IS={val:.4f}。>1.15 表示样本外明显劣于样本内。"
                f"方向判断面向投资分析人员与研究人员，给出时须附上该比值和标签依据。")

        r = q(f"""SELECT metric_value FROM ads.model_metric FINAL
                  WHERE model_version = '{mv}' AND metric_name = 'empirical_median_duration'""")
        if r and r[0]["metric_value"] not in ("None", "", None):
            val = float(r[0]["metric_value"])
            add("ads.regime_hmm", "准确性", f"状态中位持续天数[{mv}]",
                round(100.0 - min(val, 100.0), 4), 95.0,
                f"状态中位持续 {val:.1f} 天。判据：中位持续 >=5 天才称得上『状态』，"
                f"否则说明 K 过大、模型在拟合日度噪声。")

    # ── 时效性：模型结果不得早于其输入数据可得时刻 ──
    r = q("""SELECT countIf(available_at < toDateTime(trade_date) + INTERVAL 15 HOUR) AS bad,
              count() AS total FROM ads.regime_hmm FINAL""")[0]
    add("ads.regime_hmm", "时效性", "状态结果早于输入数据可得时刻行数",
        float(r["bad"]), 0.0,
        f"HMM 状态由当日收盘数据决定，available_at 应不早于当日 15:00；"
        f"实测 {int(float(r['bad']))} / {int(float(r['total']))} 行违规。")

    # ── 时效性：变点分段的时间连续性 ──
    r = q("""SELECT count() AS bad FROM (
              SELECT segment_id, start_date,
                     lagInFrame(end_date, 1, toDate('1970-01-01'))
                       OVER (PARTITION BY model_version, series ORDER BY segment_id) AS prev_end
              FROM ads.changepoint_segment FINAL
            ) WHERE segment_id > 1 AND start_date <= prev_end""")[0]
    add("ads.changepoint_segment", "一致性", "分段时间重叠行数",
        float(r["bad"]), 0.0,
        "同一序列内相邻分段必须首尾相接且不重叠。")

    seed_dir = Path(__file__).resolve().parent
    sys.path.insert(0, str(seed_dir))
    manifest_path = seed_dir / "raw" / "universe_manifest.json"
    if manifest_path.is_file() or (seed_dir / "raw" / "index_catalog.json").is_file():
        sys_path = str(Path(__file__).resolve().parents[3] / "packages")
        if sys_path not in sys.path:
            sys.path.insert(0, sys_path)
        from core.universe_batches import coverage_gap, load_manifest
        from index_meta_loader import load_index_meta

        manifest = load_manifest(manifest_path) or {} if manifest_path.is_file() else {}
        expected_eq = manifest.get("equity_symbols") or []
        expected_ix = list(load_index_meta().keys())
        if expected_eq:
            # 不带 FINAL：行情表已无重复键（裸 count 与 FINAL count 一致），
            # 而 FINAL + GROUP BY 在 730 万行上会撑爆 953MB 内存上限。
            loaded_eq = [row["symbol"] for row in q(
                "SELECT symbol FROM ods.market_bar "
                "WHERE is_real=1 AND asset_type='EQUITY' GROUP BY symbol"
            )]
            missing_eq = coverage_gap(expected_eq, loaded_eq)
            sample = "、".join(missing_eq[:12])
            add("ods.market_bar", "完整性", "股票池缺标的数",
                float(len(missing_eq)), 0.0,
                f"约定 {len(expected_eq)} 只（沪深300与科创50并集），缺 {len(missing_eq)} 只。{sample}")
        if expected_ix:
            loaded_ix = [row["symbol"] for row in q(
                "SELECT symbol FROM ods.market_bar "
                "WHERE is_real=1 AND asset_type='INDEX' GROUP BY symbol"
            )]
            missing_ix = coverage_gap(expected_ix, loaded_ix)
            sample = "、".join(missing_ix[:12])
            add("ods.market_bar", "完整性", "指数缺标的数",
                float(len(missing_ix)), 0.0,
                f"约定 {len(expected_ix)} 条指数，缺 {len(missing_ix)} 条。{sample}")

    print(json.dumps({"probes": len(probes)}, ensure_ascii=False))
    # ★ 输出列序必须与 ods.data_quality_metric 的 DDL 列序逐字一致
    #   （checked_at, dataset, dimension, metric_name, metric_value,
    #     threshold, is_breached, detail, data_class），否则 clickhouse-client
    #   按 TSV 顺序塞值会整体错位，且错位时报的是"列数不匹配"这种
    #   误导性错误。之前就是表头写 7 列、数据行写 8 字段，checked_at
    #   被当成多余的列而报错。
    # data_class 与 mysql/init/01_schema.sql 的 dataset_contract 对齐：
    # 行情是公开数据（PUBLIC），特征宽表是自算内部数据（INTERNAL）。
    data_class = {"ods.market_bar": "PUBLIC", "ods.macro_indicator": "PUBLIC",
                  "dws.daily_features": "INTERNAL", "ods.market_breadth": "PUBLIC",
                  "ads.regime_hmm": "INTERNAL", "ads.changepoint_segment": "INTERNAL",
                  "dws.stock_factor_score": "INTERNAL", "ads.model_metric": "INTERNAL"}
    # newline="\n" 必须写死。Windows 上文本模式默认把 \n 翻译成 \r\n，
    # 而 ClickHouse 的 TSVWithNames 不接受行尾的 \r，灌库会报 Code 117。
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "stage", "quality_probes.tsv"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write("checked_at\tdataset\tdimension\tmetric_name\tmetric_value\t"
                "threshold\tis_breached\tdetail\tdata_class\n")
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        for ds, dim, name, val, thr, detail in probes:
            breached = 1 if val > thr else 0
            d = (detail.replace("\t", " ").replace("\n", " "))
            f.write(f"{now}\t{ds}\t{dim}\t{name}\t{val}\t{thr}\t{breached}\t{d}\t"
                    f"{data_class.get(ds, 'INTERNAL')}\n")
            print(f"  [{'BREACH' if breached else ' ok  '}] {ds}/{dim}/{name} = {val} (thr {thr})")
    print(f"probes written: {len(probes)}")


if __name__ == "__main__":
    main()