"""compliance-svc —— 合规与可信层（差异化核心）。

赛题未要求合规，但真实投研平台里合规是准入条件。
本服务把策略引擎暴露为 HTTP API：导出前强制过检查，服务端不可绕过。
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timezone
from typing import Any

sys.path.insert(0, "/app")

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from core.audit import (  # noqa: E402
    AuditUnavailable,
    read_audit,
    write_audit,
)
from core.cors import install_cors  # noqa: E402
from core.guard import install_guard  # noqa: E402
from core.disclosure import (  # noqa: E402
    DEFAULT_POLICIES,
    DataClass,
    DisclosureChecker,
    DisclosureLevel,
    FieldPolicy,
)

app = FastAPI(title="compliance-svc", version="0.1.0")
install_guard(app)
install_cors(app)
checker = DisclosureChecker()


class ExportRequest(BaseModel):
    """导出请求。★ 服务端不允许绕过检查。"""

    resource: str = Field(..., description="被导出的资源标识")
    payload: dict[str, Any] = Field(..., description="待导出内容")


class FieldPolicyIn(BaseModel):
    dataset: str
    field: str
    data_class: DataClass
    allowed_roles: list[str]
    export_allowed: bool
    redistribution_allowed: bool
    retention_days: int
    rationale: str

    def to_domain(self) -> FieldPolicy:
        return FieldPolicy(
            dataset=self.dataset, field=self.field, data_class=self.data_class,
            allowed_roles=frozenset(self.allowed_roles),
            export_allowed=self.export_allowed,
            redistribution_allowed=self.redistribution_allowed,
            retention_days=self.retention_days, rationale=self.rationale,
        )


@app.get("/health")
def health() -> dict:
    """存活探针：只报告进程活着，不查库。

    审计库是否可用属于「就绪」，混进 /health 会让 MySQL 抖动把进程拖死。
    """
    return {"status": "ok", "service": "compliance-svc",
            "policies": len(DEFAULT_POLICIES)}


@app.get("/ready")
def ready() -> dict:
    """就绪探针：实际连一次审计库，如实报告能否留痕。"""
    try:
        rows = read_audit(limit=1)
        return {"status": "ready", "audit_store": "mysql", "audit_reachable": True,
                "audit_sample": len(rows)}
    except AuditUnavailable as e:
        # 明确报告未就绪，而不是伪装成健康
        return {"status": "not_ready", "audit_reachable": False,
                "error": str(e)[:200]}


@app.get("/api/v1/policies")
def list_policies() -> list[dict]:
    """查看当前生效的字段策略（可解释：每条都带 rationale）。"""
    return [
        {
            "dataset": p.dataset, "field": p.field,
            "data_class": p.data_class.value,
            "allowed_roles": sorted(p.allowed_roles),
            "export_allowed": p.export_allowed,
            "redistribution_allowed": p.redistribution_allowed,
            "retention_days": p.retention_days,
            "rationale": p.rationale,
        }
        for p in DEFAULT_POLICIES
    ]


@app.post("/api/v1/disclosure/check")
def check_disclosure(req: ExportRequest, request: Request) -> dict:
    """导出前合规检查。角色来自登录令牌，不读取 X-Role。"""
    claims = request.scope.get("auth") or {}
    role = str(claims.get("role") or "")
    if role not in ("analyst", "intern"):
        raise HTTPException(401, "令牌缺少角色")
    result = checker.check(req.payload, role)

    # 审计留痕：无论放行与否都记录，落 MySQL audit_log。
    # fail-closed —— 落库失败就抛 503，本次导出视为未发生。
    verdict = {"可公开披露": "allowed", "需人工审核": "review",
               "禁止导出": "blocked"}[result.level.value]
    role_denied = any(getattr(v, "rule", "") == "ROLE_ACCESS" for v in result.violations)
    if role_denied:
        verdict = "blocked"
    try:
        audit_id = write_audit(
            actor=role,
            role=role,
            action="export",
            resource=req.resource,
            result=verdict,
            data_classes=sorted({v.data_class for v in result.violations}),
            n_fields=len(req.payload),
        )
    except AuditUnavailable as e:
        raise HTTPException(status_code=503, detail={
            "level": "审计不可用",
            "message": str(e),
            "hint": "合规操作必须留痕，审计不可用时系统拒绝执行，请稍后重试。",
        })

    if result.level is DisclosureLevel.BLOCKED or role_denied:
        raise HTTPException(status_code=403, detail={
            "level": result.level.value,
            "message": f"导出被阻断：{req.resource} 含当前角色不能导出的字段",
            "violations": [v.__dict__ for v in result.violations],
            "sanitized_payload": result.sanitized_payload,
            "audit_id": audit_id,
        })

    return {
        "level": result.level.value,
        "sanitized_payload": result.sanitized_payload,
        "violations": [v.__dict__ for v in result.violations],
        "audit_id": audit_id,
        "checked_at": result.checked_at,
    }


@app.get("/api/v1/audit")
def get_audit(limit: int = 50) -> list[dict]:
    """审计查询。读 MySQL audit_log，账号同样只有 SELECT 权限。"""
    if not 1 <= limit <= 500:
        raise HTTPException(400, "limit 越界")
    try:
        return read_audit(limit)
    except AuditUnavailable as e:
        raise HTTPException(status_code=503, detail=str(e))


@app.get("/api/v1/disclosure/notice")
def notice() -> dict:
    """使用对象与输出边界。市场状态和方向面向投研人员，并附依据。"""
    return {
        "positioning": "面向投资分析人员与研究人员，给出市场状态和方向判断",
        "boundaries": [
            "输出市场状态（牛市、熊市、震荡）以及对应方向（看多、看空、中性）",
            "每条方向判断同时给出依据：模型标签、后验概率、规则映射",
            "不做自动交易执行",
        ],
        "data_classes": [d.value for d in DataClass],
    }
