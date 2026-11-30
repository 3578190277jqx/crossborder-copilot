"""Deterministic inventory alert skill."""

from typing import Any

from app.services.commerce_service import check_inventory_alerts


def run(payload: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    return check_inventory_alerts(
        context["db"],
        context["tenant_id"],
        shop_id=payload.get("shop_id") or context.get("shop_id"),
    )
