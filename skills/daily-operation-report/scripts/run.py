"""Deterministic bundle builder for daily operation report skill."""

from datetime import date
from typing import Any

from app.services.report_service import build_deterministic_report_bundle


def run(payload: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    rep_date = date.fromisoformat(payload["report_date"]) if payload.get("report_date") else None
    shop_id = payload.get("shop_id") or context.get("shop_id") or ""
    bundle = build_deterministic_report_bundle(
        context["db"],
        tenant_id=context["tenant_id"],
        shop_id=shop_id,
        target_date=rep_date,
        base_currency=payload.get("base_currency", "USD"),
    )
    return {
        "deterministic_metrics": bundle,
        "executive_summary": "Deterministic KPI snapshot computed.",
        "key_findings": [],
        "action_recommendations": [],
    }
