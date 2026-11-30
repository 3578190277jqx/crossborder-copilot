"""Order and logistics inspection endpoints (tenant-isolated, clearly labeled data_origin)."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user
from app.models.commerce import Order, OrderItem, Shipment
from app.services.commerce_service import detect_order_anomalies

router = APIRouter(prefix="/orders", tags=["orders"])


@router.get("")
def list_orders(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    orders = db.scalars(
        select(Order).where(Order.tenant_id == user.tenant_id).order_by(Order.ordered_at.desc()).limit(100)
    ).all()
    out = []
    for o in orders:
        ship = db.scalar(select(Shipment).where(Shipment.order_id == o.id))
        out.append(
            {
                "id": o.id,
                "order_no": o.order_no,
                "platform": o.platform,
                "customer_name": o.customer_name,
                "customer_country": o.customer_country,
                "status": o.status,
                "currency": o.currency,
                "gross_amount": o.gross_amount,
                "refund_amount": o.refund_amount,
                "anomaly_flag": o.anomaly_flag,
                "data_origin": o.data_origin,
                "carrier": ship.carrier if ship else "",
                "tracking_no": ship.tracking_no if ship else "",
                "shipment_status": ship.current_status if ship else "",
                "ordered_at": o.ordered_at.isoformat(),
            }
        )
    anomalies = detect_order_anomalies(db, user.tenant_id)
    return {"orders": out, "anomaly_summary": anomalies}


@router.get("/{order_no}")
def get_order_detail(order_no: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    o = db.scalar(select(Order).where(Order.order_no == order_no, Order.tenant_id == user.tenant_id))
    if o is None:
        raise HTTPException(status_code=404, detail="Order not found")
    items = db.scalars(select(OrderItem).where(OrderItem.order_id == o.id)).all()
    ship = db.scalar(select(Shipment).where(Shipment.order_id == o.id))
    return {
        "order": {
            "id": o.id,
            "order_no": o.order_no,
            "platform": o.platform,
            "customer_name": o.customer_name,
            "customer_country": o.customer_country,
            "status": o.status,
            "currency": o.currency,
            "gross_amount": o.gross_amount,
            "platform_fee": o.platform_fee,
            "shipping_cost": o.shipping_cost,
            "cogs_amount": o.cogs_amount,
            "refund_amount": o.refund_amount,
            "anomaly_flag": o.anomaly_flag,
            "data_origin": o.data_origin,
            "ordered_at": o.ordered_at.isoformat(),
        },
        "items": [
            {"sku": i.sku, "product_title": i.product_title, "quantity": i.quantity, "unit_price": i.unit_price}
            for i in items
        ],
        "shipment": (
            {
                "carrier": ship.carrier,
                "tracking_no": ship.tracking_no,
                "current_status": ship.current_status,
                "estimated_delivery": ship.estimated_delivery,
                "events": ship.events_json,
            }
            if ship
            else None
        ),
    }
