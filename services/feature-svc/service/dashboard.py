"""看板聚合。调用已有查询函数，不新写 SQL。披露提示失败时该字段为空。"""
from __future__ import annotations

import os
from datetime import date


def _num(value):
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _notice(authorization: str | None) -> str | None:
    try:
        import httpx
        headers = {}
        if authorization:
            headers["Authorization"] = authorization
        base = os.getenv("COMPLIANCE_URL", "http://compliance-svc:8004").rstrip("/")
        resp = httpx.get(
            f"{base}/api/v1/disclosure/notice",
            headers=headers,
            timeout=2.0,
        )
        resp.raise_for_status()
        body = resp.json()
        text = body.get("positioning")
        return text if isinstance(text, str) and text else None
    except Exception:  # noqa: BLE001
        return None


def assemble_dashboard(trade_date: str, authorization: str | None = None) -> dict:
    try:
        date.fromisoformat(trade_date)
    except ValueError:
        return {
            "status": "ERROR",
            "trade_date": trade_date,
            "message": "日期格式须为 YYYY-MM-DD",
            "hmm_label": None,
            "posterior": None,
            "model_version": None,
            "kind": None,
            "hmm_trade_date": None,
            "direction": None,
            "equity_weight": None,
            "defensive_weight": None,
            "basis": None,
            "baseline_regime": None,
            "baseline_model_version": None,
            "baseline_kind": None,
            "disclosure_notice": None,
        }

    from service.app import model_allocation, model_compare, model_regime_latest

    latest = model_regime_latest()
    allocation = model_allocation()
    compared = model_compare(trade_date, trade_date)
    series = compared.get("series") or []
    row = series[0] if series else {}
    hmm_ok = latest.get("status") == "OK"
    alloc_ok = allocation.get("status") == "OK"
    return {
        "status": "OK" if hmm_ok else latest.get("status", "NO_DATA"),
        "trade_date": trade_date,
        "message": None if hmm_ok else latest.get("message"),
        "hmm_label": latest.get("regime_label") if hmm_ok else None,
        "posterior": _num(latest.get("posterior")) if hmm_ok else None,
        "model_version": latest.get("model_version") if hmm_ok else None,
        "kind": latest.get("kind") if hmm_ok else None,
        "hmm_trade_date": str(latest.get("trade_date")) if hmm_ok and latest.get("trade_date") else None,
        "direction": allocation.get("direction") if alloc_ok else None,
        "equity_weight": _num(allocation.get("equity_weight")) if alloc_ok else None,
        "defensive_weight": _num(allocation.get("defensive_weight")) if alloc_ok else None,
        "basis": allocation.get("basis") if alloc_ok else None,
        "baseline_regime": row.get("baseline_regime"),
        "baseline_model_version": row.get("baseline_model_version"),
        "baseline_kind": (compared.get("baseline") or {}).get("kind"),
        "disclosure_notice": _notice(authorization),
    }
