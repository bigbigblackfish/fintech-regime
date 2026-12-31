"""主办方模型的纯函数。不连接数据库。"""
from core.gyzq_model import (
    accept_surprise_row,
    liquidity_label,
    quantile_linear,
    rolling_std,
    rolling_z,
    sample_std,
    spread_label,
    step_change,
    surprise_value,
    weights_unit,
)


def test_first_return_is_empty_and_later_is_ratio():
    rets = step_change([10.0, 11.0, None, 12.0], ratio=True)
    assert rets[0] is None
    assert abs(rets[1] - 0.1) < 1e-12
    assert rets[2] is None
    assert rets[3] is None


def test_yield_change_keeps_zero_level():
    changes = step_change([2.0, 2.0, 1.5], ratio=False)
    assert changes[0] is None
    assert changes[1] == 0.0
    assert changes[2] == -0.5


def test_vol_stays_empty_until_window_is_full():
    rets = [None] + [0.01] * 20
    vols = rolling_std(rets, 20)
    assert all(v is None for v in vols[:20])
    assert vols[20] is not None
    assert abs(vols[20] - sample_std([0.01] * 20)) < 1e-12


def test_spread_terciles():
    lo, hi = quantile_linear([1, 2, 3, 4, 5, 6], 1 / 3), quantile_linear([1, 2, 3, 4, 5, 6], 2 / 3)
    assert spread_label(lo - 0.01, lo, hi) == "倒挂"
    assert spread_label(lo, lo, hi) == "平坦"
    assert spread_label((lo + hi) / 2, lo, hi) == "平坦"
    assert spread_label(hi, lo, hi) == "平坦"
    assert spread_label(hi + 0.01, lo, hi) == "陡峭"
    assert spread_label(None, lo, hi) == ""


def test_turnover_z_window():
    values = [float(i) for i in range(1, 62)]
    zs = rolling_z(values, 60)
    assert all(z is None for z in zs[:59])
    window = values[:60]
    mu = sum(window) / 60
    hand = (window[-1] - mu) / sample_std(window)
    assert abs(zs[59] - hand) < 1e-12
    assert liquidity_label(-1.1) == "偏紧"
    assert liquidity_label(-1) == "正常"
    assert liquidity_label(0) == "正常"
    assert liquidity_label(1) == "正常"
    assert liquidity_label(1.1) == "偏松"
    assert liquidity_label(None) == ""


def test_surprise_rejects_empty_forecast():
    assert accept_surprise_row("1", "", "2", 2) is False
    assert accept_surprise_row("1", None, "2", 2) is False
    assert accept_surprise_row(None, "1", "2", 2) is False
    assert accept_surprise_row("1", "下调", "2", 2) is False
    assert accept_surprise_row("1", "3.2%", "2", 2.0) is True
    assert surprise_value(2.0, None, 1.0) is None
    assert surprise_value(2.0, 1.0, 0.0) is None
    assert surprise_value(3.0, 1.0, 2.0) == 1.0


def test_weight_square_sum():
    assert weights_unit([0.6, 0.8])
    assert not weights_unit([0.6, 0.6])


if __name__ == "__main__":
    import traceback
    failed = 0
    for name, fn in list(globals().items()):
        if not name.startswith("test_"):
            continue
        try:
            fn()
            print("ok", name)
        except Exception:
            failed += 1
            traceback.print_exc()
    raise SystemExit(failed)
