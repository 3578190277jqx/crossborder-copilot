"""Simulated ERP & Store Provider backed by DB records clearly tagged data_origin='simulated'."""

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.base import AdapterStatus
from app.models.commerce import Order, OrderItem, Shipment
from app.models.product import ProductDraft


class MockCommerceProvider:
    provider_id = "mock_erp"

    def __init__(self, db: Session) -> None:
        self.db = db

    def get_status(self) -> AdapterStatus:
        return AdapterStatus(
            provider_id=self.provider_id,
            display_name="Mock Enterprise ERP & Store (Simulated)",
            mode="simulated",
            is_configured=True,
            is_live_api=False,
            capabilities=["fetch_products", "fetch_orders", "order_query", "logistics_tracking"],
            message="Active simulated sandbox data source. Clearly labeled data_origin='simulated' across UI & reports.",
            required_credentials=[],
        )

    def fetch_products(self, tenant_id: str, shop_id: str) -> list[dict[str, Any]]:
        rows = self.db.scalars(
            select(ProductDraft).where(ProductDraft.tenant_id == tenant_id, ProductDraft.shop_id == shop_id)
        ).all()
        return [
            {
                "id": p.id,
                "sku": p.sku,
                "title": p.source_title,
                "category": p.category,
                "base_price": p.base_price,
                "cost_amount": p.cost_amount,
                "stock_qty": p.stock_qty,
                "safety_stock": p.safety_stock,
                "data_origin": p.data_origin,
            }
            for p in rows
        ]

    def fetch_orders(self, tenant_id: str, shop_id: str, days: int = 7) -> list[dict[str, Any]]:
        cutoff = datetime.now(UTC) - timedelta(days=days)
        orders = self.db.scalars(
            select(Order)
            .where(Order.tenant_id == tenant_id, Order.shop_id == shop_id, Order.ordered_at >= cutoff)
            .order_by(Order.ordered_at.desc())
        ).all()
        results: list[dict[str, Any]] = []
        for o in orders:
            items = self.db.scalars(select(OrderItem).where(OrderItem.order_id == o.id)).all()
            results.append(
                {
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
                    "items": [
                        {
                            "sku": it.sku,
                            "product_title": it.product_title,
                            "quantity": it.quantity,
                            "unit_price": it.unit_price,
                            "unit_cost": it.unit_cost,
                        }
                        for it in items
                    ],
                }
            )
        return results

    def get_order_by_no(self, tenant_id: str, order_no: str) -> dict[str, Any] | None:
        o = self.db.scalar(
            select(Order).where(Order.tenant_id == tenant_id, Order.order_no == order_no.strip())
        )
        if not o:
            return None
        items = self.db.scalars(select(OrderItem).where(OrderItem.order_id == o.id)).all()
        return {
            "order_no": o.order_no,
            "platform": o.platform,
            "status": o.status,
            "customer_country": o.customer_country,
            "currency": o.currency,
            "gross_amount": o.gross_amount,
            "refund_amount": o.refund_amount,
            "anomaly_flag": o.anomaly_flag,
            "data_origin": o.data_origin,
            "ordered_at": o.ordered_at.isoformat(),
            "items": [
                {"sku": it.sku, "product_title": it.product_title, "quantity": it.quantity, "unit_price": it.unit_price}
                for it in items
            ],
        }

    def get_shipment_tracking(self, tenant_id: str, order_no: str) -> dict[str, Any] | None:
        s = self.db.scalar(
            select(Shipment).where(Shipment.tenant_id == tenant_id, Shipment.order_no == order_no.strip())
        )
        if not s:
            return None
        return {
            "order_no": s.order_no,
            "carrier": s.carrier,
            "tracking_no": s.tracking_no,
            "current_status": s.current_status,
            "estimated_delivery": s.estimated_delivery,
            "events": s.events_json,
            "updated_at": s.updated_at.isoformat(),
        }

    def export_listing(self, tenant_id: str, product_payload: dict[str, Any], export_format: str = "csv") -> dict[str, Any]:
        return {
            "status": "simulated_export_only",
            "message": "Mock provider does not push to live marketplaces; use CSV/JSON export artifact.",
            "product_sku": product_payload.get("sku"),
        }
