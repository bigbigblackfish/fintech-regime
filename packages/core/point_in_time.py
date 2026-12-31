"""
时点正确性（Point-in-Time Correctness）—— 创新点一的实现核心。

问题：宏观数据（PMI 月频）与行情（高频）时间轴天然不同步。
直接用最新值 join 历史行情 = 前视偏差，回测虚高，结论不可信。

解法：把「特征何时可得」作为一等元数据随数据流动，
      并用守卫在运行时阻断任何可能的泄露。
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


class LookAheadBiasError(ValueError):
    """检测到前视偏差。

    ★ 刻意继承 ValueError 而非降级为 warning：
      合规红线不允许「知道有错但继续跑」。这类问题必须让流程中断。
    """


@dataclass(frozen=True)
class AsOfJoinSpec:
    """一次 as-of join 的合法性与容差声明。"""

    left_field: str           # 事件时间，如 trade_date
    right_field: str          # 特征可得时点，如 available_at
    max_lag_days: int         # 允许的最大陈旧天数，超出视为数据缺失
    publication_lag_days: int  # 已知发布时滞（PMI 月末发布 → 约 15 天）


def asof_join(
    left: pd.DataFrame,
    right: pd.DataFrame,
    spec: AsOfJoinSpec,
) -> pd.DataFrame:
    """向后（backward）as-of join。

    约束：只匹配 ``right.available_at <= left.event_time`` 的记录。

    关键点：``right_field`` 必须是**真实可得时刻**，而非统计期结束日。
    对宏观数据二者相差可达 15 天以上，这是回测可信度的分水岭。
    """
    merged = pd.merge_asof(
        left.sort_values(spec.left_field),
        right.sort_values(spec.right_field),
        left_on=spec.left_field,
        right_on=spec.right_field,
        # ★ 主防线：backward 方向在结构上就不可能匹配到「晚于左表」的值。
        #   当右值晚于左值时 merge_asof 返回 NaN，而非错误地向前取值。
        direction="backward",
        allow_exact_matches=True,
        tolerance=pd.Timedelta(days=spec.max_lag_days),
    )

    # ── 后置断言（纵深防御，非主防线）─────────────────────────
    #   注意：由于上面已是 backward 方向，此断言在正常路径下不会触发。
    #   它真正的作用是拦截「配置被改坏」的情况，例如：
    #     · direction 被误改成 "nearest"（一个常见且隐蔽的失误）
    #     · 时区不一致导致比较失效
    #     · merge_asof 未来行为变更
    #   保留它是为了让这类问题在运行时立刻炸掉，而不是安静地产出错误回测。
    leaked = merged[
        merged[spec.right_field].notna()
        & (merged[spec.right_field] > merged[spec.left_field])
    ]
    if not leaked.empty:
        raise LookAheadBiasError(
            f"前视偏差：{len(leaked)} 行的特征可得时点晚于事件时点。"
            f"这通常意味着 merge_asof 的 direction 被误配置为非 backward，"
            f"或两侧时间列时区不一致。首个违规样本：\n{leaked.head()}"
        )

    # ── 陈旧度显式化：让下游模型知道「这个特征是多久以前的」──
    merged[f"{spec.right_field}_staleness_days"] = (
        merged[spec.left_field] - merged[spec.right_field]
    ).dt.days
    return merged


def assert_no_leakage(df: pd.DataFrame, event_col: str, avail_col: str) -> None:
    """独立校验函数，供 CI 与测试调用。

    与 asof_join 内置守卫互为双保险：即使有人绕过 asof_join
    直接构造 DataFrame，这条仍能拦住。
    """
    bad = df[df[avail_col].notna() & (df[avail_col] > df[event_col])]
    if not bad.empty:
        raise LookAheadBiasError(
            f"前视偏差：{len(bad)} 行 {avail_col} 晚于 {event_col}"
        )
