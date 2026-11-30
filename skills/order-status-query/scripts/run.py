"""Deterministic order query skill."""

from typing import Any

from app.services.commerce_service import query_order_status


def run(payload: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    return query_order_status(context["db"], context["tenant_id"], payload["order_no"])
