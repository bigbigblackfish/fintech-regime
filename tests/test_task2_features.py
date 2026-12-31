"""日频特征、降维、异常检测与状态映射。不依赖数据库。"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages"))

from core.allocation import allocation_hint  # noqa: E402
from core.anomaly import robust_scores  # noqa: E402
from core.feature_reduce import fit_pca, select_columns  # noqa: E402
from core.features import compute_features, covariance_spectral_gap  # noqa: E402
from core.regime_label import hmm_label_to_regime  # noqa: E402


def _bars(n: int = 80, start: float = 100.0) -> pd.DataFrame:
    dates = pd.bdate_range("2024-01-02", periods=n)
    close = start * np.cumprod(1 + np.full(n, 0.001))
    close[0] = start
    return pd.DataFrame({
        "symbol": "600519.SH",
        "trade_date": dates,
        "open": close,
        "high": close * 1.01,
        "low": close * 0.99,
        "close": close,
        "amount": np.full(n, 1_000_000.0),
    })


def test_short_window_stays_empty():
    feat = compute_features(_bars(5))
    row = feat.iloc[0]
    assert pd.isna(row["ret_1d"])
    assert pd.isna(row["vol_20d"])
    assert pd.isna(row["mom_20d"])
    assert pd.isna(row["skew_20d"])
    assert pd.isna(row["breakout_20"])
    assert pd.isna(row["liquidity_20d"])
    assert row["ret_1d"] != 0


def test_unchanged_close_is_zero_and_first_day_is_empty():
    bars = _bars(25)
    bars.loc[3, "close"] = bars.loc[2, "close"]
    feat = compute_features(bars)
    assert pd.isna(feat["ret_1d"].iloc[0])
    assert feat["ret_1d"].iloc[3] == 0
    assert pd.isna(feat["vol_20d"].iloc[19])
    assert pd.notna(feat["vol_20d"].iloc[20])


def test_slope_of_straight_line_is_one():
    bars = _bars(25)
    bars["close"] = np.arange(len(bars), dtype=float) + 10
    feat = compute_features(bars)
    assert pd.isna(feat["trend_slope_20"].iloc[18])
    assert abs(feat["trend_slope_20"].iloc[19] - 1.0) < 1e-9


def test_daily_feature_assets_cover_landed_types():
    from core.features import DAILY_FEATURE_ASSETS
    assert DAILY_FEATURE_ASSETS == ("EQUITY", "INDEX", "BOND", "COMMODITY", "FX")


def test_vol_starts_after_full_window():
    feat = compute_features(_bars(40))
    assert feat["vol_20d"].iloc[:20].isna().all()
    assert pd.notna(feat["vol_20d"].iloc[20])
    assert pd.notna(feat["reversal_5d"].iloc[5])
    assert feat["reversal_5d"].iloc[5] == -feat["ret_5d"].iloc[5]


def test_breakout_uses_prior_window_only():
    bars = _bars(30)
    bars.loc[bars.index[-1], "close"] = 10_000.0
    feat = compute_features(bars)
    assert feat["breakout_20"].iloc[-1] == 1.0
    assert pd.isna(feat["breakout_20"].iloc[19])


def test_select_drops_duplicate_column():
    rng = np.random.default_rng(0)
    base = rng.normal(size=80)
    frame = pd.DataFrame({
        "a": base,
        "b": base * 1.01 + rng.normal(scale=0.01, size=80),
        "c": rng.normal(size=80),
    })
    kept = select_columns(frame, threshold=0.85)
    assert "a" in kept or "b" in kept
    assert not ("a" in kept and "b" in kept)
    assert "c" in kept


def test_pca_fits_only_on_given_rows_and_explains_variance():
    rng = np.random.default_rng(1)
    latent = rng.normal(size=100)
    frame = pd.DataFrame({
        "x1": latent + rng.normal(scale=0.05, size=100),
        "x2": latent * 0.8 + rng.normal(scale=0.05, size=100),
        "x3": rng.normal(size=100),
        "x4": rng.normal(size=100),
    })
    train = frame.iloc[:60]
    model = fit_pca(train, variance=0.9)
    scores = model.transform(frame)
    assert scores.shape == (100, model.n_components)
    assert model.explained_ratio.sum() >= 0.9 - 1e-9
    assert np.isfinite(scores[60:]).all()


def test_pca_row_with_missing_value_is_empty():
    rng = np.random.default_rng(2)
    frame = pd.DataFrame(rng.normal(size=(40, 3)), columns=["a", "b", "c"])
    model = fit_pca(frame, variance=0.99, min_rows=20)
    probe = frame.copy()
    probe.loc[0, "b"] = np.nan
    scores = model.transform(probe)
    assert np.isnan(scores[0]).all()
    assert np.isfinite(scores[1]).all()


def test_anomaly_flags_a_spike_and_ignores_empty():
    s = pd.Series([0.01] * 30 + [5.0] + [0.01] * 10)
    s.iloc[3] = np.nan
    out = robust_scores(s, z_cut=3.5)
    assert bool(out["is_anomaly"].iloc[30])
    assert not bool(out["is_anomaly"].iloc[3])
    assert pd.isna(out["score"].iloc[3])


def test_spectral_gap_is_between_zero_and_one():
    rng = np.random.default_rng(3)
    dates = pd.bdate_range("2024-01-02", periods=80)
    common = rng.normal(size=80)
    data = {f"s{i}": common + rng.normal(scale=0.3, size=80) for i in range(10)}
    gap = covariance_spectral_gap(pd.DataFrame(data, index=dates), window=20, min_names=8)
    valid = gap.dropna()
    assert len(valid) > 0
    assert ((valid >= 0) & (valid <= 1)).all()
    assert pd.isna(gap.iloc[0])


def test_label_and_allocation():
    assert hmm_label_to_regime("牛市-低波动") == "BULL"
    assert hmm_label_to_regime("熊市-高波动") == "BEAR"
    assert hmm_label_to_regime("震荡") == "RANGE"
    hint = allocation_hint("BEAR")
    assert hint["direction"] == "看空"
    assert "BEAR" in hint["basis"]
    assert hint["equity_weight"] + hint["defensive_weight"] == 1.0
    assert hint["equity_weight"] < allocation_hint("BULL")["equity_weight"]
    assert allocation_hint("BULL")["direction"] == "看多"
    assert allocation_hint("RANGE")["direction"] == "中性"
