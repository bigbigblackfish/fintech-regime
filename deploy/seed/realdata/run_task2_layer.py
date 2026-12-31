#!/usr/bin/env python3
"""用已经入库的日频特征，做特征选择、PCA 和异常检测，并写入结果表。

标准化和主成分只在训练窗截止日之前拟合，再应用到全样本。
市场中位数只用股票和指数。债券、商品、汇率的代码以 JY: 开头，收益率和价格回报不放进同一个中位数。
指数价格读明细层。同一模型版本先删旧分区再写入，避免和上一轮结果叠在一起。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from urllib.request import Request, urlopen

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "packages"))

from core.anomaly import robust_scores  # noqa: E402
from core.feature_reduce import fit_pca, select_columns  # noqa: E402
from core.features import covariance_spectral_gap, risk_appetite  # noqa: E402

ENV = {}
for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        ENV[k.strip()] = v.strip().strip('"').strip("'")

CH = (os.environ.get("CH_HTTP", "").strip()
      or f"http://127.0.0.1:{ENV.get('CH_HTTP_PORT', '8123')}/")
if not CH.endswith("/"):
    CH += "/"
AUTH = (ENV["CH_USER"], ENV["CH_PASSWORD"])
PCA_VERSION = "pca-market-v1"
ANOMALY_VERSION = "robust-mad-v1"
STRUCT_VERSION = "structure-v1"
TRAIN_END = "2025-06-30"
QSET = "SETTINGS max_memory_usage=250000000, max_threads=1"


def _post(sql: str, body: bytes | None = None) -> str:
    import base64
    token = base64.b64encode(f"{AUTH[0]}:{AUTH[1]}".encode()).decode()
    req = Request(CH, data=body if body is not None else sql.encode(), method="POST")
    req.add_header("Authorization", f"Basic {token}")
    if body is not None:
        from urllib.parse import urlencode
        req = Request(CH + "?" + urlencode({"query": sql}), data=body, method="POST")
        req.add_header("Authorization", f"Basic {token}")
    with urlopen(req, timeout=120) as resp:
        text = resp.read().decode()
    if text.startswith("Code:"):
        raise RuntimeError(text[:800])
    return text


def ch(sql: str) -> str:
    return _post(sql)


def insert_tsv(table: str, frame: pd.DataFrame) -> None:
    body = frame.to_csv(sep="\t", index=False, na_rep="\\N").encode()
    _post(f"INSERT INTO {table} FORMAT TSVWithNames", body)


def drop_version(table: str, version: str) -> None:
    """删掉该模型版本已有分区。分区键不含版本的表改为同步删除行。"""
    rows = ch(
        "SELECT DISTINCT partition_id FROM system.parts "
        f"WHERE database = 'ads' AND table = '{table}' AND active = 1 "
        f"AND partition LIKE '%{version}%' FORMAT TSV"
    )
    ids = [line.strip() for line in rows.splitlines() if line.strip()]
    if ids:
        for part_id in ids:
            ch(f"ALTER TABLE ads.{table} DROP PARTITION ID '{part_id}'")
        return
    ch(
        f"ALTER TABLE ads.{table} DELETE WHERE model_version = '{version}' "
        "SETTINGS mutations_sync = 1"
    )


def main() -> None:
    raw = ch(
        "SELECT toString(trade_date) AS trade_date, "
        "median(ret_1d) AS ret_1d, median(vol_20d) AS vol_20d, "
        "median(mom_20d) AS mom_20d, median(mom_60d) AS mom_60d, "
        "median(ma_dev_20) AS ma_dev_20, median(corr_to_mkt_60d) AS corr_to_mkt_60d, "
        "median(downside_vol_20d) AS downside_vol_20d, "
        "median(max_drawdown_60d) AS max_drawdown_60d, "
        "any(vol_dispersion) AS vol_dispersion, "
        "any(pmi_manufacturing) AS pmi_manufacturing "
        "FROM dws.daily_features FINAL "
        "WHERE feature_version = 'real-feat-v1' AND symbol NOT LIKE 'JY:%' "
        f"GROUP BY trade_date ORDER BY trade_date {QSET} FORMAT TSVWithNames"
    )
    panel = pd.read_csv(pd.io.common.StringIO(raw), sep="\t", na_values=["\\N"])
    panel["trade_date"] = pd.to_datetime(panel["trade_date"])
    for col in panel.columns:
        if col != "trade_date":
            panel[col] = pd.to_numeric(panel[col], errors="coerce")
    panel = panel.set_index("trade_date").sort_index()
    # 早期窗口被写成 0 的波动不拿来拟合。
    panel = panel[panel["vol_20d"].notna() & (panel["vol_20d"] > 0)].copy()
    feature_cols = [c for c in panel.columns if c != "trade_date"]
    # 特征选择只用训练窗：一是与「只在训练窗拟合」的无前视原则一致，
    # 二是扩池重建后宏观列在 2025 年前的行全空，按全样本非空计数入选会把训练窗清空。
    kept = select_columns(panel.loc[:TRAIN_END, feature_cols], threshold=0.85, min_obs=60)
    if len(kept) < 2:
        raise RuntimeError(f"可用特征不足: {kept}")
    train = panel.loc[:TRAIN_END, kept]
    model = fit_pca(train, variance=0.9, min_rows=60)
    scores = model.transform(panel[kept])
    pca = pd.DataFrame({
        "trade_date": panel.index.strftime("%Y-%m-%d"),
        "model_version": PCA_VERSION,
        "pc1": scores[:, 0],
        "pc2": scores[:, 1] if scores.shape[1] > 1 else np.nan,
        "n_components": model.n_components,
        "explained_variance": float(model.explained_ratio.sum()),
        "n_features_in": len(feature_cols),
        "n_features_selected": len(kept),
        "selected_features": ",".join(kept),
        "is_train": (panel.index <= pd.Timestamp(TRAIN_END)).astype(int),
    })
    drop_version("pca_daily", PCA_VERSION)
    insert_tsv("ads.pca_daily", pca)

    flags = robust_scores(panel["vol_20d"], z_cut=3.5)
    anomaly = pd.DataFrame({
        "trade_date": panel.index.strftime("%Y-%m-%d"),
        "model_version": ANOMALY_VERSION,
        "series": "median_vol_20d",
        "score": flags["score"].to_numpy(),
        "is_anomaly": flags["is_anomaly"].astype(int).to_numpy(),
        "method": "robust-mad",
    })
    drop_version("anomaly_daily", ANOMALY_VERSION)
    insert_tsv("ads.anomaly_daily", anomaly)

    # 谱间隙用指数收益，股票横截面太大，这里只用宽基指数。
    idx = ch(
        "SELECT toString(trade_date) AS trade_date, symbol, close "
        "FROM dwd.bar_daily "
        "WHERE asset_type = 'INDEX' AND is_real = 1 "
        f"ORDER BY trade_date {QSET} FORMAT TSVWithNames"
    )
    bars = pd.read_csv(pd.io.common.StringIO(idx), sep="\t", na_values=["\\N"])
    bars["trade_date"] = pd.to_datetime(bars["trade_date"])
    wide = bars.pivot_table(index="trade_date", columns="symbol", values="close", aggfunc="last")
    rets = np.log(wide / wide.shift(1))
    gap = covariance_spectral_gap(rets, window=60, min_names=6)
    breadth = ch(
        "SELECT toString(trade_date) AS trade_date, pct_above_ma20 "
        "FROM ods.market_breadth FINAL ORDER BY trade_date " + QSET + " FORMAT TSVWithNames"
    )
    br = pd.read_csv(pd.io.common.StringIO(breadth), sep="\t", na_values=["\\N"])
    br["trade_date"] = pd.to_datetime(br["trade_date"])
    br = br.drop_duplicates("trade_date").set_index("trade_date").sort_index()
    appetite = risk_appetite(br["pct_above_ma20"])
    both = pd.concat([gap.rename("cov_spectral_gap"), appetite.rename("risk_appetite")], axis=1)
    both = both.dropna(how="all")
    struct = pd.DataFrame({
        "trade_date": both.index.strftime("%Y-%m-%d"),
        "model_version": STRUCT_VERSION,
        "cov_spectral_gap": both["cov_spectral_gap"].to_numpy(),
        "risk_appetite": both["risk_appetite"].to_numpy(),
    })
    drop_version("market_structure_daily", STRUCT_VERSION)
    insert_tsv("ads.market_structure_daily", struct)

    summary = {
        "pca_rows": int(len(pca)),
        "pca": model.summary(),
        "anomaly_days": int(anomaly["is_anomaly"].sum()),
        "structure_rows": int(len(struct)),
        "train_end": TRAIN_END,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
