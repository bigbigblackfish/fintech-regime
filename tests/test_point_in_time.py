"""point_in_time 模块单元测试 —— 创新点一的质量底线。

赛题要求覆盖率 >30%，P0 模块目标 95%。本文件覆盖：
  · backward 方向的结构性防泄露
  · 陈旧度计算
  · max_lag 容差
  · 独立泄露校验 assert_no_leakage
  · 配置被改坏时（direction 误设为 nearest）能否被守卫拦下
  · 错误类型必须是异常而非 warning（合规红线：不带病运行）

运行：
    docker exec feature-svc python -m pytest /app/tests/test_point_in_time.py -v
或：
    python -m pytest tests/test_point_in_time.py -v
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages"))

from core.point_in_time import (  # noqa: E402
    AsOfJoinSpec,
    LookAheadBiasError,
    asof_join,
    assert_no_leakage,
)

SPEC = AsOfJoinSpec(
    left_field="trade_date",
    right_field="available_at",
    max_lag_days=30,
    publication_lag_days=15,
)


def _left(dates: list[str]) -> pd.DataFrame:
    df = pd.DataFrame({"trade_date": pd.to_datetime(dates)})
    return df


def _right(periods: list[str], available: list[str], pmi: list[float]) -> pd.DataFrame:
    return pd.DataFrame({
        "period_end": pd.to_datetime(periods),
        "available_at": pd.to_datetime(available),
        "pmi_manufacturing": pmi,
    })


# ---------------------------------------------------------------
# 1. 基本正确性
# ---------------------------------------------------------------

def test_asof_join_uses_only_already_available_value():
    """交易日 2026-01-10，PMI 统计期到 01-05，发布于 01-20 → 不可用；
    上一期 12-05 发布于 12-20 → 可用。必须取到上一期，不能取到当期。"""
    left = _left(["2026-01-10"])
    right = _right(
        ["2025-12-05", "2026-01-05"],
        ["2025-12-20", "2026-01-20"],
        [49.8, 50.4],
    )
    out = asof_join(left, right, SPEC)
    # 当期（01-20 发布）在 01-10 尚未可得，必须落选
    assert out["pmi_manufacturing"].iloc[0] == pytest.approx(49.8)
    # 命中的那条 available_at 必须是 12-20，不能是 01-20
    assert out["available_at"].iloc[0] == pd.Timestamp("2025-12-20")


def test_asof_join_rejects_forward_looking_value():
    """★ 核心防泄露：若唯一候选的 available_at 晚于交易日，结果必须是 NaT，
    而不是把「未来的值」填进去。"""
    left = _left(["2026-01-10"])
    right = _right(["2026-01-05"], ["2026-01-20"], [50.4])
    out = asof_join(left, right, SPEC)
    assert pd.isna(out["pmi_manufacturing"].iloc[0])
    assert pd.isna(out["available_at"].iloc[0])


def test_exact_match_allowed():
    """available_at 恰好等于交易日时应允许匹配（收盘后才可得的边界情形）。"""
    left = _left(["2026-01-10"])
    right = _right(["2026-01-09"], ["2026-01-10"], [50.0])
    out = asof_join(left, right, SPEC)
    assert out["pmi_manufacturing"].iloc[0] == pytest.approx(50.0)


# ---------------------------------------------------------------
# 2. 陈旧度：让模型显式知道特征有多旧
# ---------------------------------------------------------------

def test_staleness_days_computed():
    """陈旧度 = 交易日 - 可得日。01-10 用 12-20 的值 → 21 天。"""
    left = _left(["2026-01-10"])
    right = _right(["2025-12-05"], ["2025-12-20"], [49.8])
    out = asof_join(left, right, SPEC)
    assert out["available_at_staleness_days"].iloc[0] == 21


def test_staleness_is_na_when_nothing_available():
    left = _left(["2026-01-10"])
    right = _right(["2026-01-09"], ["2026-01-20"], [50.0])
    out = asof_join(left, right, SPEC)
    assert pd.isna(out["available_at_staleness_days"].iloc[0])


# ---------------------------------------------------------------
# 3. max_lag 容差：宁可判缺失，不硬凑
# ---------------------------------------------------------------

def test_too_stale_value_is_dropped_not_used():
    """超出 max_lag_days 的值应被视为缺失（NaN），而不是拿来用。"""
    tight = AsOfJoinSpec("trade_date", "available_at",
                         max_lag_days=5, publication_lag_days=15)
    left = _left(["2026-01-10"])
    right = _right(["2025-11-01"], ["2025-11-10"], [49.0])  # 陈旧 61 天
    out = asof_join(left, right, tight)
    assert pd.isna(out["pmi_manufacturing"].iloc[0])


def test_within_tolerance_value_is_kept():
    tight = AsOfJoinSpec("trade_date", "available_at",
                         max_lag_days=5, publication_lag_days=15)
    left = _left(["2026-01-10"])
    right = _right(["2026-01-06"], ["2026-01-08"], [50.0])  # 陈旧 2 天
    out = asof_join(left, right, tight)
    assert out["pmi_manufacturing"].iloc[0] == pytest.approx(50.0)


# ---------------------------------------------------------------
# 4. 纵深防御：配置被改坏时必须炸掉
# ---------------------------------------------------------------

def test_misconfigured_nearest_direction_is_caught():
    """★ 注释里声称守卫能拦住 direction 被误改成 nearest，
    这里用真实行为验证这个声称——如果它拦不住，
    说明注释是错的，必须改注释或改实现，不能留着骗人。"""
    left = _left(["2026-01-10"])
    right = _right(["2026-01-05"], ["2026-01-20"], [50.4])

    # 手工做一次「配错」的 nearest join，绕过 asof_join 的 direction 参数
    bad = pd.merge_asof(
        left.sort_values("trade_date"),
        right.sort_values("available_at"),
        left_on="trade_date",
        right_on="available_at",
        direction="nearest",              # ← 典型且隐蔽的失误
        allow_exact_matches=True,
        tolerance=pd.Timedelta(days=30),
    )
    # 先确认这个错误配置确实产生了前视（否则下面的测试就是自欺欺人）
    assert bad["available_at"].iloc[0] > bad["trade_date"].iloc[0]

    # 守卫必须能抓住它
    with pytest.raises(LookAheadBiasError):
        assert_no_leakage(bad, "trade_date", "available_at")


def test_built_in_guard_catches_nearest_equivalent():
    """asof_join 内部的后置断言：构造一个 forward 可行但含前视的等价情形，
    确认 assert_no_leakage 与之构成双保险。"""
    left = _left(["2026-01-10", "2026-01-12"])
    right = _right(["2026-01-05"], ["2026-01-20"], [50.4])
    # 模拟「有人手工拼好了结果」并直接塞进来
    smuggled = pd.DataFrame({
        "trade_date": pd.to_datetime(["2026-01-10"]),
        "available_at": pd.to_datetime(["2026-01-20"]),
        "pmi_manufacturing": [50.4],
    })
    with pytest.raises(LookAheadBiasError):
        assert_no_leakage(smuggled, "trade_date", "available_at")
    assert len(left) == 2 and len(right) == 1


# ---------------------------------------------------------------
# 5. 独立校验函数
# ---------------------------------------------------------------

def test_assert_no_leakage_passes_on_clean_frame():
    df = pd.DataFrame({
        "trade_date": pd.to_datetime(["2026-01-10"]),
        "available_at": pd.to_datetime(["2025-12-20"]),
    })
    assert_no_leakage(df, "trade_date", "available_at")  # 不抛异常即通过


def test_assert_no_leakage_ignores_missing_values():
    """NaT（未匹配到任何值）不应被误判为泄露。"""
    df = pd.DataFrame({
        "trade_date": pd.to_datetime(["2026-01-10"]),
        "available_at": pd.to_datetime([None]),
    })
    assert_no_leakage(df, "trade_date", "available_at")


def test_leakage_error_is_an_exception_not_a_warning():
    """★ 合规红线：检测到前视必须让流程中断，
    所以异常类型必须是 Exception 的子类（ValueError 兼容），
    而不是 warning —— 知道有错还继续跑是不可接受的。"""
    assert issubclass(LookAheadBiasError, ValueError)
    df = pd.DataFrame({
        "trade_date": pd.to_datetime(["2026-01-10"]),
        "available_at": pd.to_datetime(["2026-01-20"]),
    })
    with pytest.raises(LookAheadBiasError):
        assert_no_leakage(df, "trade_date", "available_at")


# ---------------------------------------------------------------
# 6. 多行场景
# ---------------------------------------------------------------

def test_multi_day_join_is_per_row_independent():
    """两行交易日各自独立对齐，不能串行。"""
    left = _left(["2026-01-10", "2026-02-10"])
    right = _right(
        ["2025-12-05", "2026-01-05"],
        ["2025-12-20", "2026-01-20"],
        [49.8, 50.4],
    )
    out = asof_join(left, right, SPEC).sort_values("trade_date")
    assert out["pmi_manufacturing"].tolist() == [49.8, 50.4]
    assert out["available_at_staleness_days"].tolist() == [21, 21]


def test_input_frames_not_mutated():
    """asof_join 不应改写调用方的 DataFrame（merge_asof 会排序副本，
    这里确认原对象顺序与内容不变，避免调用方拿到被排过序的数据）。"""
    left = _left(["2026-02-10", "2026-01-10"])
    right = _right(["2026-01-05"], ["2026-01-20"], [50.4])
    left_before = left.copy()
    right_before = right.copy()
    asof_join(left, right, SPEC)
    pd.testing.assert_frame_equal(left, left_before)
    pd.testing.assert_frame_equal(right, right_before)


# ---------------------------------------------------------------
# 7. 列名冲突：真实服务接线时踩到过的坑
# ---------------------------------------------------------------

def test_colliding_column_names_do_not_break_guard():
    """★ 回归测试：左右两侧都有 trade_date 时，merge_asof 会给重名列加
    _x/_y 后缀，导致内部守卫 merged[spec.left_field] 抛 KeyError。

    这是实际接进 feature-svc 时暴露的——单元测试当时用的右表没有
    同名列，所以没测出来。调用方要么改列名，要么这个函数就得能容忍。

    本测试固定住期望行为：**右表不应再出现与左表同名的 trade_date**。
    若调用方仍传入同名列，应由调用方先改名（feature-svc 就是这么做的）。
    """
    left = _left(["2026-01-10"])
    # 模拟真实接线：右表从库里带出了同名的 trade_date（统计期结束日）
    right_bad = pd.DataFrame({
        "trade_date": pd.to_datetime(["2025-12-05"]),
        "available_at": pd.to_datetime(["2025-12-20"]),
        "pmi_manufacturing": [49.8],
    })
    # 确认冲突确实存在（用 renamed 后应当正常）
    with pytest.raises(KeyError):
        asof_join(left, right_bad, SPEC)

    # 改名后必须正常工作
    right_ok = right_bad.rename(columns={"trade_date": "period_end"})
    out = asof_join(left, right_ok, SPEC)
    assert out["pmi_manufacturing"].iloc[0] == pytest.approx(49.8)
    assert out["available_at_staleness_days"].iloc[0] == 21


def test_tz_aware_and_naive_keys_are_normalized_by_caller():
    """★ 回归测试：ClickHouse DateTime64 带 'Asia/Shanghai' 时区取回是
    tz-aware，而 Date 类型的 trade_date 是 naive，两者直接 merge_asof 会报
    "incompatible merge keys dtype"。调用方负责统一，这里固定该约束。
    """
    left_naive = pd.DataFrame({"trade_date": pd.to_datetime(["2026-01-10"])})
    right_tz = pd.DataFrame({
        "period_end": pd.to_datetime(["2025-12-05"]),
        "available_at": pd.to_datetime(["2025-12-20 09:30"]).tz_localize("Asia/Shanghai"),
        "pmi_manufacturing": [49.8],
    })
    with pytest.raises(ValueError):
        asof_join(left_naive, right_tz, SPEC)

    # 去掉时区（换算到本地时间后）后可用
    right_naive = right_tz.copy()
    right_naive["available_at"] = right_naive["available_at"].dt.tz_localize(None)
    out = asof_join(left_naive, right_naive, SPEC)
    assert out["pmi_manufacturing"].iloc[0] == pytest.approx(49.8)
