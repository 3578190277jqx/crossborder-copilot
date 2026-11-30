"""Deterministic commerce lookups: orders, logistics tracking, order anomalies, and inventory alerts."""

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.mock_provider import MockCommerceProvider
from app.models.commerce import Order
from app.models.product import ProductDraft


def query_order_status(db: Session, tenant_id: str, order_no: str) -> dict[str, Any]:
    provider = MockCommerceProvider(db)
    order = provider.get_order_by_no(tenant_id, order_no)
    if order is None:
        return {"found": False, "order_no": order_no, "message": f"Order '{order_no}' not found in tenant records."}
    return {"found": True, **order}


def query_logistics_tracking(db: Session, tenant_id: str, order_no: str) -> dict[str, Any]:
    provider = MockCommerceProvider(db)
    tracking = provider.get_shipment_tracking(tenant_id, order_no)
    if tracking is None:
        return {
            "found": False,
            "order_no": order_no,
            "message": f"No shipment tracking found for order '{order_no}'.",
        }
    return {"found": True, **tracking}


def detect_order_anomalies(
    db: Session,
    tenant_id: str,
    shop_id: str | None = None,
    dispatch_sla_hours: int = 48,
) -> dict[str, Any]:
    stmt = select(Order).where(Order.tenant_id == tenant_id)
    if shop_id:
        stmt = stmt.where(Order.shop_id == shop_id)
    orders = db.scalars(stmt.order_by(Order.ordered_at.desc())).all()
    now = datetime.now(UTC)
    sla_cutoff = now - timedelta(hours=dispatch_sla_hours)

    anomalies: list[dict[str, Any]] = []
    for o in orders:
        ordered_utc = o.ordered_at.replace(tzinfo=UTC) if o.ordered_at.tzinfo is None else o.ordered_at
        if o.anomaly_flag:
            anomalies.append(
                {
                    "order_no": o.order_no,
                    "status": o.status,
                    "reason": o.anomaly_flag,
                    "severity": "high" if o.status in ("delayed", "refunded") else "medium",
                    "gross_amount": o.gross_amount,
                    "currency": o.currency,
                }
            )
        elif o.status == "paid" and ordered_utc < sla_cutoff:
            anomalies.append(
                {
                    "order_no": o.order_no,
                    "status": o.status,
                    "reason": f"paid_unshipped_exceeded_{dispatch_sla_hours}h_sla",
                    "severity": "high",
                    "gross_amount": o.gross_amount,
                    "currency": o.currency,
                }
            )
    return {
        "total_scanned": len(orders),
        "anomaly_count": len(anomalies),
        "anomalies": anomalies,
    }


def check_inventory_alerts(
    db: Session,
    tenant_id: str,
    shop_id: str | None = None,
) -> dict[str, Any]:
    stmt = select(ProductDraft).where(ProductDraft.tenant_id == tenant_id)
    if shop_id:
        stmt = stmt.where(ProductDraft.shop_id == shop_id)
    products = db.scalars(stmt).all()

    alerts: list[dict[str, Any]] = []
    for p in products:
        if p.stock_qty <= p.safety_stock:
            level = "critical" if p.stock_qty <= max(5, p.safety_stock // 3) else "warning"
            recommended_reorder = max(p.safety_stock * 3 - p.stock_qty, 20)
            alerts.append(
                {
                    "sku": p.sku,
                    "title": p.source_title,
                    "stock_qty": p.stock_qty,
                    "safety_stock": p.safety_stock,
                    "severity": level,
                    "recommended_reorder_qty": recommended_reorder,
                    "data_origin": p.data_origin,
                }
            )
    return {
        "total_skus": len(products),
        "alert_count": len(alerts),
        "alerts": alerts,
    }
