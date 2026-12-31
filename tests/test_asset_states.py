"""资产状态的纯计算。不连数据库。"""
import sys
from datetime import date
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "feature-svc"))

from service.asset_states import (  # noqa: E402
    build_bond,
    build_macro,
    change_over,
    percentile_of,
    static_factor,
    two_state_markov,
)


def test_percentile_of_last_is_top():
    assert percentile_of([1, 2, 3, 4, 5], 5) == 100
    assert percentile_of([1, 2, 3, 4, 5], 1) == 20


def test_change_over_twenty_steps():
    levels = list(range(1, 23))
    # 22 / 1 - 1, steps=20 uses index -21 which is levels[1] == 2? 
    # size 22, -20-1 = -21, levels[-21] is the second element (index 1) = 2
    # levels[-1] = 22, 22/2 - 1 = 10
    assert abs(change_over(levels, 20) - (22 / 2 - 1)) < 1e-9


def test_two_state_ends_in_high_mean():
    rng = np.random.default_rng(7)
    low = 100 * np.exp(np.cumsum(rng.normal(-0.002, 0.004, 180)))
    high = low[-1] * np.exp(np.cumsum(rng.normal(0.004, 0.004, 80)))
    fitted = two_state_markov(np.concatenate([low, high]), n_iter=15)
    assert fitted is not None
    assert fitted["post_high"] > 0.6
    assert fitted["mu_high"] > fitted["mu_low"]


def test_static_factor_rises_with_pmi():
    pmi = np.linspace(48, 52, 24)
    other = np.linspace(0, 1, 24)
    factor = static_factor([pmi.tolist(), other.tolist(), other.tolist(), other.tolist()])
    assert factor is not None
    assert factor["loadings"][0] > 0
    assert factor["latest"] > factor["median"]


def test_bond_spread_uses_yield_not_price():
    def query(_sql):
        y1 = [("2024-01-{:02d}".format(i), 2.0) for i in range(1, 29)]
        y1 += [("2024-02-01", 2.0), ("2024-02-02", 2.0)]
        y5 = [(d, v + 0.8) for d, v in y1[:-1]] + [("2024-02-02", 1.5)]
        # rebuild clean 40 common days
        days = [f"2024-03-{i:02d}" for i in range(1, 32)] + [f"2024-04-{i:02d}" for i in range(1, 10)]
        rows = []
        for i, day in enumerate(days):
            rows.append(("JY:600020005", day, 2.0))
            rows.append(("JY:600020009", day, 2.0 + (0.9 if i < len(days) - 1 else -0.2)))
        return rows

    layer = build_bond(query)
    assert layer["state"] == "倒挂"
    assert "收益率" in layer["sentence"]


def test_macro_pmi_only_when_panel_is_short():
    def query(_sql):
        rows = []
        for i in range(3):
            day = date(2026, i + 1, 28).isoformat()
            rows.append(("110166523", day, day, 51.2))
        return rows

    layer = build_macro(query, today=date(2026, 4, 1))
    assert layer["state"] == "扩张"
    assert layer["decider_label"] == "制造业PMI"
