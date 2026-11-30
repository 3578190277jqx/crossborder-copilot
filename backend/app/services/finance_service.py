"""Deterministic financial, FX, profit, margin, and anomaly calculation service. NEVER delegates math to LLM."""

from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.commerce import Order, OrderItem

# Reference spot FX rates relative to 1 USD (configurable per enterprise later)
FX_TO_USD: dict[str, float] = {
    "USD": 1.0,
    "EUR": 1.08,
    "GBP": 1.27,
    "JPY": 0.0066,
    "CNY": 0.138,
    "CAD": 0.72,
    "AUD": 0.65,
}


def convert_currency(amount: float, from_currency: str, to_currency: str = "USD") -> float:
    src = (from_currency or "USD").upper()
    dst = (to_currency or "USD").upper()
    if src == dst:
        return round(amount, 2)
    usd_val = amount * FX_TO_USD.get(src, 1.0)
    dst_rate = FX_TO_USD.get(dst, 1.0)
    return round(usd_val / dst_rate, 2)


def calculate_order_profit(
    *,
    gross_amount: float,
    refund_amount: float = 0.0,
    cogs_amount: float = 0.0,
    platform_fee: float = 0.0,
    shipping_cost: float = 0.0,
    currency: str = "USD",
    target_currency: str = "USD",
    platform_fee_rate: float | None = None,
) -> dict[str, Any]:
    """Pure deterministic profit & margin formula."""
    gross = convert_currency(gross_amount, currency, target_currency)
    refund = convert_currency(refund_amount, currency, target_currency)
    cogs = convert_currency(cogs_amount, currency, target_currency)
    shipping = convert_currency(shipping_cost, currency, target_currency)

    if platform_fee == 0.0 and platform_fee_rate is not None:
        fee = round(gross * platform_fee_rate, 2)
    else:
        fee = convert_currency(platform_fee, currency, target_currency)

    net_revenue = round(gross - refund, 2)
    gross_profit = round(net_revenue - cogs - fee - shipping, 2)
    margin_pct = round((gross_profit / net_revenue) * 100.0, 2) if net_revenue > 0 else 0.0
    refund_rate_pct = round((refund / gross) * 100.0, 2) if gross > 0 else 0.0

    return {
        "currency": target_currency.upper(),
        "gross_revenue": gross,
        "refund_amount": refund,
        "net_revenue": net_revenue,
        "cogs_amount": cogs,
        "platform_fee": fee,
        "shipping_cost": shipping,
        "gross_profit": gross_profit,
        "gross_margin_pct": margin_pct,
        "refund_rate_pct": refund_rate_pct,
    }


def compute_daily_metrics(
    db: Session,
    tenant_id: str,
    shop_id: str | None = None,
    target_date: date | None = None,
    base_currency: str = "USD",
) -> dict[str, Any]:
    """Deterministically aggregates target date vs trailing 7-day baseline from persisted orders."""
    rep_date = target_date or datetime.now(UTC).date()
    day_start = datetime(rep_date.year, rep_date.month, rep_date.day, tzinfo=UTC)
    day_end = day_start + timedelta(days=1)
    baseline_start = day_start - timedelta(days=7)

    stmt = select(Order).where(Order.tenant_id == tenant_id, Order.ordered_at >= baseline_start, Order.ordered_at < day_end)
    if shop_id:
        stmt = stmt.where(Order.shop_id == shop_id)
    all_orders = db.scalars(stmt).all()

    day_orders = [o for o in all_orders if day_start <= o.ordered_at.replace(tzinfo=UTC) < day_end]
    # If target_date has 0 orders in demo mode, aggregate most recent 24h window relative to latest order?
    # No: seed generates orders for today & past 7 days, and if empty we cleanly report 0s (never fabricate!).
    prev_orders = [o for o in all_orders if o.ordered_at.replace(tzinfo=UTC) < day_start]

    gross_rev = 0.0
    refund_amt = 0.0
    cogs_amt = 0.0
    fee_amt = 0.0
    ship_amt = 0.0
    delayed_count = 0
    refunded_count = 0
    data_origins: set[str] = set()

    order_ids = [o.id for o in day_orders]
    items_by_order: dict[str, list[OrderItem]] = defaultdict(list)
    if order_ids:
        for item in db.scalars(select(OrderItem).where(OrderItem.order_id.in_(order_ids))).all():
            items_by_order[item.order_id].append(item)

    sku_stats: dict[str, dict[str, Any]] = {}
    for o in day_orders:
        data_origins.add(o.data_origin)
        gross_rev += convert_currency(o.gross_amount, o.currency, base_currency)
        refund_amt += convert_currency(o.refund_amount, o.currency, base_currency)
        cogs_amt += convert_currency(o.cogs_amount, o.currency, base_currency)
        fee_amt += convert_currency(o.platform_fee, o.currency, base_currency)
        ship_amt += convert_currency(o.shipping_cost, o.currency, base_currency)
        if o.status == "delayed" or o.anomaly_flag:
            delayed_count += 1
        if o.status == "refunded" or o.refund_amount > 0:
            refunded_count += 1

        for it in items_by_order.get(o.id, []):
            s = sku_stats.setdefault(
                it.sku,
                {"sku": it.sku, "product_title": it.product_title, "units": 0, "revenue": 0.0, "cogs": 0.0},
            )
            s["units"] += it.quantity
            s["revenue"] = round(s["revenue"] + convert_currency(it.unit_price * it.quantity, o.currency, base_currency), 2)
            s["cogs"] = round(s["cogs"] + convert_currency(it.unit_cost * it.quantity, o.currency, base_currency), 2)

    summary = calculate_order_profit(
        gross_amount=gross_rev,
        refund_amount=refund_amt,
        cogs_amount=cogs_amt,
        platform_fee=fee_amt,
        shipping_cost=ship_amt,
        currency=base_currency,
        target_currency=base_currency,
    )

    # Trailing 7d daily average revenue
    prev_rev_total = sum(convert_currency(o.gross_amount, o.currency, base_currency) for o in prev_orders)
    prev_daily_avg_rev = round(prev_rev_total / 7.0, 2) if prev_orders else 0.0
    prev_daily_avg_orders = round(len(prev_orders) / 7.0, 2) if prev_orders else 0.0

    rev_vs_7d_pct = (
        round(((summary["gross_revenue"] - prev_daily_avg_rev) / prev_daily_avg_rev) * 100.0, 2)
        if prev_daily_avg_rev > 0
        else 0.0
    )

    top_skus = sorted(sku_stats.values(), key=lambda x: x["revenue"], reverse=True)[:5]

    anomalies: list[dict[str, Any]] = []
    if prev_daily_avg_rev > 0 and rev_vs_7d_pct <= -20.0:
        anomalies.append(
            {
                "code": "revenue_drop",
                "severity": "high",
                "message": f"Daily revenue (${summary['gross_revenue']}) dropped {abs(rev_vs_7d_pct)}% vs 7-day average (${prev_daily_avg_rev}).",
            }
        )
    if summary["refund_rate_pct"] >= 8.0:
        anomalies.append(
            {
                "code": "refund_spike",
                "severity": "high",
                "message": f"Refund rate reached {summary['refund_rate_pct']}% (threshold 8.0%).",
            }
        )
    if summary["net_revenue"] > 0 and summary["gross_margin_pct"] < 15.0:
        anomalies.append(
            {
                "code": "low_margin",
                "severity": "medium",
                "message": f"Gross margin is {summary['gross_margin_pct']}% (below 15.0% target).",
            }
        )
    if delayed_count > 0:
        anomalies.append(
            {
                "code": "order_delay_detected",
                "severity": "medium",
                "message": f"{delayed_count} order(s) flagged with dispatch or transit delay.",
            }
        )

    return {
        "report_date": rep_date.isoformat(),
        "order_count": len(day_orders),
        "refunded_order_count": refunded_count,
        "delayed_order_count": delayed_count,
        "avg_order_value": round(summary["gross_revenue"] / len(day_orders), 2) if day_orders else 0.0,
        "prev_7d_avg_revenue": prev_daily_avg_rev,
        "prev_7d_avg_orders": prev_daily_avg_orders,
        "revenue_vs_7d_pct": rev_vs_7d_pct,
        "top_skus": top_skus,
        "data_origins": sorted(data_origins) or ["none"],
        **summary,
        "anomalies": anomalies,
    }
