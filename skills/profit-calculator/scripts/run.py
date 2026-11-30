"""Deterministic profit calculator skill."""

from typing import Any

from app.services.finance_service import calculate_order_profit


def run(payload: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    return calculate_order_profit(
        gross_amount=float(payload["gross_amount"]),
        refund_amount=float(payload.get("refund_amount", 0.0)),
        cogs_amount=float(payload.get("cogs_amount", 0.0)),
        platform_fee=float(payload.get("platform_fee", 0.0)),
        platform_fee_rate=payload.get("platform_fee_rate"),
        shipping_cost=float(payload.get("shipping_cost", 0.0)),
        currency=payload.get("currency", "USD"),
        target_currency=payload.get("target_currency", "USD"),
    )
