"""方向粗配对。不连接数据库。

2026-08-03～2026-11-03 的实测分布：牛熊 14 日里 9 日同向，另有 16 日基线与 HMM 都是震荡。
旧分子把这 16 日也算进去，25/14 = 1.7857。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "feature-svc"))

from service.direction_agreement import direction_agreement_rate, direction_counts  # noqa: E402


def _window_20260803() -> list[tuple[str, str]]:
    return (
        [("熊市", "熊市-低波动")] * 9
        + [("熊市", "震荡")] * 3
        + [("牛市", "震荡")] * 2
        + [("震荡", "熊市-低波动")] * 13
        + [("震荡", "震荡")] * 16
    )


def test_range_matches_do_not_push_rate_above_one():
    pairs = _window_20260803()
    agree, n_bull_bear = direction_counts(pairs)
    assert n_bull_bear == 14
    assert agree == 9
    assert direction_agreement_rate(pairs) == 0.6429


def test_old_numerator_was_the_bug():
    pairs = _window_20260803()
    old_agree = sum(1 for base, hmm in pairs if str(hmm).startswith(base))
    _, n_bull_bear = direction_counts(pairs)
    assert old_agree == 25
    assert round(old_agree / n_bull_bear, 4) == 1.7857


def test_stress_and_empty_window_stay_out():
    pairs = [("压力", "压力"), ("震荡", "震荡")]
    assert direction_counts(pairs) == (0, 0)
    assert direction_agreement_rate(pairs) is None


def test_high_low_vol_both_count_as_same_direction():
    pairs = [("牛市", "牛市-高波动"), ("牛市", "牛市-低波动"), ("熊市", "牛市-低波动")]
    assert direction_counts(pairs) == (2, 3)
    assert direction_agreement_rate(pairs) == 0.6667
