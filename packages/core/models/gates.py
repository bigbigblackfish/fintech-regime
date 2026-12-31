"""模型启用与数据形态守卫。页面不能绕过这里。"""
from __future__ import annotations

SURFACES = frozenset({"research"})
BLOCKED_EFFECT = frozenset({"blocked", "unevaluated"})


def shape_refusal(expected: str, given: str) -> dict | None:
    """形态对不上时返回空结果。对得上返回 None，由调用方继续计算。"""
    if given == expected:
        return None
    return {
        "status": "NO_DATA",
        "state": "",
        "sentence": "",
        "message": "数据形态与模型登记不一致，结果留空。",
    }


def patch_error(row: dict, enabled: bool | None, publish_to: list[str] | None) -> str | None:
    """返回拒绝原因。允许这次修改时返回 None。"""
    if publish_to is not None:
        if any(item not in SURFACES for item in publish_to):
            return "发布版面只能是研究页。"
    turning_on = enabled is True and not bool(row.get("enabled"))
    if turning_on:
        if not str(row.get("code_ref") or "").strip():
            return "没有实现位置，不能启用。"
        if str(row.get("effectiveness_status") or "") in BLOCKED_EFFECT:
            return "有效性尚未计算或输入不足，不能启用。"
    return None
