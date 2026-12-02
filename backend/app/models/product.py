"""Product drafts, multilingual localizations, compliance checks, and export logs."""

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.tenant import _now, _uuid


class ProductDraft(Base):
    __tablename__ = "product_drafts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"), nullable=False, index=True)
    shop_id: Mapped[str] = mapped_column(String(36), ForeignKey("shops.id"), nullable=False, index=True)
    sku: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    source_title: Mapped[str] = mapped_column(String(300), nullable=False)
    source_description: Mapped[Text] = mapped_column(Text, default="", nullable=False)
    category: Mapped[str] = mapped_column(String(120), default="General", nullable=False)
    brand: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    cost_amount: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    base_price: Mapped[float] = mapped_column(Float, nullable=False)
    currency: Mapped[str] = mapped_column(String(10), default="USD", nullable=False)
    weight_kg: Mapped[float] = mapped_column(Float, default=0.5, nullable=False)
    stock_qty: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    safety_stock: Mapped[int] = mapped_column(Integer, default=20, nullable=False)
    attributes_json: Mapped[dict] = mapped_column(JSON, default=dict)
    target_platform: Mapped[str] = mapped_column(String(40), default="shopify", nullable=False)
    target_languages: Mapped[list] = mapped_column(JSON, default=lambda: ["en", "de", "ja"])
    status: Mapped[str] = mapped_column(
        String(32), default="imported", nullable=False, index=True
    )  # imported | processing | waiting_approval | approved | rejected | exported
    compliance_status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)  # pending | pass | warning | blocked
    compliance_issues: Mapped[list] = mapped_column(JSON, default=list)
    data_origin: Mapped[str] = mapped_column(String(32), default="simulated", nullable=False)
    latest_workflow_run_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class ProductLocalization(Base):
    __tablename__ = "product_localizations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    product_id: Mapped[str] = mapped_column(String(36), ForeignKey("product_drafts.id", ondelete="CASCADE"), nullable=False, index=True)
    language: Mapped[str] = mapped_column(String(16), nullable=False)  # en / de / ja / es / fr
    generated_title: Mapped[str] = mapped_column(String(300), nullable=False)
    bullet_points: Mapped[list] = mapped_column(JSON, default=list)
    generated_description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    seo_keywords: Mapped[list] = mapped_column(JSON, default=list)
    localization_notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    is_human_edited: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ListingExport(Base):
    __tablename__ = "listing_exports"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    product_id: Mapped[str] = mapped_column(String(36), ForeignKey("product_drafts.id", ondelete="CASCADE"), nullable=False, index=True)
    # csv_file | shopify | amazon_sp_api | tiktok_shop | ebay
    channel: Mapped[str] = mapped_column(String(40), default="csv_file", nullable=False)
    export_format: Mapped[str] = mapped_column(String(20), nullable=False)  # csv / json / api
    target_platform: Mapped[str] = mapped_column(String(40), nullable=False)
    # Empty for API channels: the artifact is the marketplace record, not a local file.
    file_path: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    # exported_file_only | not_configured | delivered | rejected | failed
    delivery_status: Mapped[str] = mapped_column(String(40), default="exported_file_only", nullable=False)
    delivery_reason: Mapped[str] = mapped_column(String(40), default="", server_default="", nullable=False)
    external_id: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # Outbound request as actually built (credentials stripped before persisting).
    request_json: Mapped[dict] = mapped_column(JSON, default=dict)
    response_excerpt: Mapped[str] = mapped_column(String(2000), default="", nullable=False)
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
