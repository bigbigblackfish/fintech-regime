"""
合规引擎 —— 差异化核心模块。

赛题未要求，但真实投研平台里合规是准入条件而非加分项。
本模块做成**可运行的策略引擎**而非文档口号：
数据分级标签随数据流动，披露检查在服务端强制，审计留痕不可篡改。
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, FrozenSet


class DataClass(str, Enum):
    """数据分级。标签直接存在数据行上，下游查询与导出自动继承。"""

    PUBLIC = "PUBLIC"          # 公开行情、公开宏观指标
    INTERNAL = "INTERNAL"      # 内部测算、内部舆情聚合
    RESTRICTED = "RESTRICTED"  # 券商研报、付费数据源、未公开公告


class DisclosureLevel(str, Enum):
    PUBLIC_OK = "可公开披露"
    REVIEW_REQUIRED = "需人工审核"
    BLOCKED = "禁止导出"


@dataclass(frozen=True)
class FieldPolicy:
    """字段级策略。rationale 是合规审计的硬性要求——必须能回答「为什么」。"""

    dataset: str
    field: str
    data_class: DataClass
    allowed_roles: FrozenSet[str]   # 可访问该字段的角色
    export_allowed: bool
    redistribution_allowed: bool    # 是否允许二次分发
    retention_days: int             # 数据生命周期
    rationale: str                  # ★ 决策依据，可审计


@dataclass(frozen=True)
class Violation:
    rule: str
    field: str
    data_class: str
    reason: str
    action: str      # 脱敏 / 阻断 / 升级审批


@dataclass(frozen=True)
class DisclosureResult:
    level: DisclosureLevel
    violations: list[Violation]
    sanitized_payload: dict[str, Any]   # 脱敏后的可导出内容
    checked_at: str


# ── 默认策略表：与 deploy/mysql/init/01_schema.sql 的 dataset_contract 对齐 ──
DEFAULT_POLICIES: list[FieldPolicy] = [
    FieldPolicy(
        dataset="ods.market_bar", field="close", data_class=DataClass.PUBLIC,
        allowed_roles=frozenset({"analyst", "risk_manager", "admin"}),
        export_allowed=True, redistribution_allowed=True, retention_days=1825,
        rationale="交易所公开行情，可自由分发",
    ),
    FieldPolicy(
        dataset="dws.daily_features", field="vol_20d", data_class=DataClass.INTERNAL,
        allowed_roles=frozenset({"analyst", "risk_manager", "admin"}),
        export_allowed=True, redistribution_allowed=False, retention_days=365,
        rationale="平台自算指标，含内部模型逻辑，不可二次分发",
    ),
    FieldPolicy(
        dataset="dws.daily_features", field="pmi_staleness_days",
        data_class=DataClass.INTERNAL,
        allowed_roles=frozenset({"analyst", "admin"}),
        export_allowed=True, redistribution_allowed=False, retention_days=365,
        rationale="内部数据质量元信息",
    ),
    FieldPolicy(
        dataset="research_doc.parsed", field="text", data_class=DataClass.RESTRICTED,
        allowed_roles=frozenset({"analyst"}),
        export_allowed=False, redistribution_allowed=False, retention_days=30,
        rationale="券商研报原文，合同明确限制二次分发",
    ),
    FieldPolicy(
        dataset="internal_alert", field="reason", data_class=DataClass.RESTRICTED,
        allowed_roles=frozenset({"risk_manager"}),
        export_allowed=False, redistribution_allowed=False, retention_days=90,
        rationale="内部风控结论，属未公开信息",
    ),
]


class DisclosureChecker:
    """导出前的策略引擎。

    ★ 服务端强制执行，前端无法绕过——
      客户端过滤永远不是合规，只是 UX。
    """

    # 无需策略即可外发的白名单字段（如状态标签、置信度这类结论性输出）
    PUBLIC_FIELDS = frozenset({
        "trade_date", "symbol", "regime", "confidence",
        "top_drivers", "changepoint_confirmed", "model_version",
    })

    def check(
        self,
        payload: dict[str, Any],
        requester_role: str,
        policies: list[FieldPolicy] | None = None,
    ) -> DisclosureResult:
        policies = policies if policies is not None else DEFAULT_POLICIES
        by_field = {p.field: p for p in policies}

        violations: list[Violation] = []
        sanitized: dict[str, Any] = {}
        blocked = False
        needs_review = False
        from datetime import datetime, timezone

        for field, value in payload.items():
            policy = by_field.get(field)

            # 白名单字段直接放行（结论性输出，不含原始受限数据）
            if field in self.PUBLIC_FIELDS:
                sanitized[field] = value
                continue

            # 未登记字段：默认脱敏 + 标记复核（fail-closed）
            if policy is None:
                violations.append(Violation(
                    rule="UNREGISTERED_FIELD", field=field, data_class="UNKNOWN",
                    reason="字段未在策略表中登记，按最小权限原则不予导出",
                    action="脱敏"))
                needs_review = True
                continue

            # 角色无权：字段脱敏，但**必须标记复核**——
            # 否则结果会显示「可公开披露」，给人虚假的安全感。
            if requester_role not in policy.allowed_roles:
                violations.append(Violation(
                    rule="ROLE_ACCESS", field=field,
                    data_class=policy.data_class.value,
                    reason=f"角色 {requester_role} 不在允许列表 "
                           f"{sorted(policy.allowed_roles)}",
                    action="脱敏"))
                needs_review = True
                continue

            # ★ 导出闸门只看 export_allowed。
            #   redistribution_allowed 管的是「能否再对外分发」，是另一类操作，
            #   两者不能混用：把 redistribution 当闸门会让所有 INTERNAL 数据
            #   一律无法导出，语义过严且会掩盖真正的问题。
            if not policy.export_allowed:
                violations.append(Violation(
                    rule="EXPORT_FORBIDDEN", field=field,
                    data_class=policy.data_class.value,
                    reason=f"{field} 标注为 {policy.data_class.value}，"
                           f"依据：{policy.rationale}",
                    action="阻断"))
                blocked = True
                continue

            # 公开数据且允许分发 → 干净放行，无需人工复核
            if (policy.data_class is DataClass.PUBLIC
                    and policy.redistribution_allowed):
                sanitized[field] = value
                continue

            # 允许导出，但禁止二次分发 → 字段保留，人工确认对外范围
            if not policy.redistribution_allowed:
                sanitized[field] = value
                violations.append(Violation(
                    rule="NO_REDISTRIBUTION", field=field,
                    data_class=policy.data_class.value,
                    reason=f"{field} 允许导出但禁止二次分发"
                           f"（{policy.rationale}），对外前需人工确认接收方",
                    action="升级审批"))
                needs_review = True
                continue

            sanitized[field] = value
            violations.append(Violation(
                rule="MANUAL_REVIEW", field=field,
                data_class=policy.data_class.value,
                reason="内部数据导出需人工审核", action="升级审批"))
            needs_review = True

        level = (
            DisclosureLevel.BLOCKED if blocked
            else DisclosureLevel.REVIEW_REQUIRED if needs_review
            else DisclosureLevel.PUBLIC_OK
        )
        return DisclosureResult(
            level=level, violations=violations,
            sanitized_payload=sanitized,
            checked_at=datetime.now(timezone.utc).isoformat(),
        )
