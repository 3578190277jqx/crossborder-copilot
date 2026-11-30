"""Orders, Order Items, Shipments, Daily Metric Snapshots, and Daily Operation Reports."""

from datetime import date, datetime

from sqlalchemy import JSON, Date, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.tenant import _now, _uuid


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"), nullable=False, index=True)
    shop_id: Mapped[str] = mapped_column(String(36), ForeignKey("shops.id"), nullable=False, index=True)
    order_no: Mapped[str] = mapped_column(String(80), unique=True, nullable=False, index=True)
    platform: Mapped[str] = mapped_column(String(40), nullable=False)
    customer_name: Mapped[str] = mapped_column(String(120), nullable=False)
    customer_country: Mapped[str] = mapped_column(String(10), default="US", nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)  # paid | shipped | delivered | refunded | cancelled | delayed
    currency: Mapped[str] = mapped_column(String(10), default="USD", nullable=False)
    gross_amount: Mapped[float] = mapped_column(Float, nullable=False)
    platform_fee: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    shipping_cost: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    cogs_amount: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    refund_amount: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    anomaly_flag: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    data_origin: Mapped[str] = mapped_column(String(32), default="simulated", nullable=False)
    ordered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)


class OrderItem(Base):
    __tablename__ = "order_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    order_id: Mapped[str] = mapped_column(String(36), ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True)
    sku: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    product_title: Mapped[str] = mapped_column(String(255), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[float] = mapped_column(Float, nullable=False)
    unit_cost: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)


class Shipment(Base):
    __tablename__ = "shipments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    order_id: Mapped[str] = mapped_column(String(36), ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True)
    order_no: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    carrier: Mapped[str] = mapped_column(String(64), nullable=False)
    tracking_no: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    current_status: Mapped[str] = mapped_column(String(40), nullable=False)  # label_created | in_transit | customs | out_for_delivery | delivered | exception
    estimated_delivery: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    events_json: Mapped[list] = mapped_column(JSON, default=list)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class DailyReport(Base):
    __tablename__ = "daily_reports"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"), nullable=False, index=True)
    shop_id: Mapped[str] = mapped_column(String(36), ForeignKey("shops.id"), nullable=False, index=True)
    report_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    base_currency: Mapped[str] = mapped_column(String(10), default="USD", nullable=False)
    metrics_json: Mapped[dict] = mapped_column(JSON, default=dict)  # Deterministic computed metrics
    anomalies_json: Mapped[list] = mapped_column(JSON, default=list)
    inventory_alerts_json: Mapped[list] = mapped_column(JSON, default=list)
    ai_summary_markdown: Mapped[str] = mapped_column(Text, default="", nullable=False)
    delivery_channels: Mapped[list] = mapped_column(JSON, default=list)  # Explicit delivery audit log
    # Numeric-consistency audit of the AI narrative vs the deterministic metrics.
    consistency_json: Mapped[dict] = mapped_column(JSON, default=dict)
    # Webhook dispatch retry state (same philosophy as CS reply delivery).
    webhook_url: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    dispatch_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_dispatch_error: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    data_origin: Mapped[str] = mapped_column(String(32), default="simulated", nullable=False)
    workflow_run_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
