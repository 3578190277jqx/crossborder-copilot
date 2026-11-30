"""Deterministic order anomaly detection skill."""

from typing import Any

from app.services.commerce_service import detect_order_anomalies


def run(payload: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    return detect_order_anomalies(
        context["db"],
        context["tenant_id"],
        shop_id=context.get("shop_id"),
        dispatch_sla_hours=int(payload.get("dispatch_sla_hours", 48)),
    )
