"""Deterministic logistics tracking skill."""

from typing import Any

from app.services.commerce_service import query_logistics_tracking


def run(payload: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    return query_logistics_tracking(context["db"], context["tenant_id"], payload["order_no"])
