"""Customer Service sessions, messages, citations, and handoff/support tickets."""

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.tenant import _now, _uuid


class CustomerSession(Base):
    __tablename__ = "customer_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"), nullable=False, index=True)
    shop_id: Mapped[str] = mapped_column(String(36), ForeignKey("shops.id"), nullable=False, index=True)
    customer_name: Mapped[str] = mapped_column(String(120), default="Buyer", nullable=False)
    customer_email: Mapped[str] = mapped_column(String(180), default="", nullable=False)
    channel: Mapped[str] = mapped_column(String(40), default="web_widget", nullable=False)
    detected_language: Mapped[str] = mapped_column(String(16), default="en", nullable=False)
    order_no: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(32), default="open", nullable=False)  # open | escalated | resolved
    data_origin: Mapped[str] = mapped_column(String(32), default="simulated", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class CustomerMessage(Base):
    __tablename__ = "customer_messages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    session_id: Mapped[str] = mapped_column(String(36), ForeignKey("customer_sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    sender: Mapped[str] = mapped_column(String(20), nullable=False)  # customer | ai_draft | human_agent
    content: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(String(16), default="en", nullable=False)
    intent: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    citations_json: Mapped[list] = mapped_column(JSON, default=list)
    tool_results_json: Mapped[list] = mapped_column(JSON, default=list)
    requires_human_handoff: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    handoff_reason: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    prompt_injection_flagged: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    workflow_run_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # Delivery state lives here, not on `sender`: an AI reply that never reached the
    # customer must not be indistinguishable from one that did.
    # draft -> approved -> sent | not_configured | in_workbench_only
    delivery_status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False)
    delivery_channel: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    delivery_note: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Retry state: failed deliveries are rescheduled with exponential backoff instead of
    # waiting for a human to click "send" again.
    delivery_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_delivery_error: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    # Citation integrity: llm_cited (all tags verified) | auto_top_k | partially_unverified | none
    citation_mode: Mapped[str] = mapped_column(String(24), default="", nullable=False)
    unverified_citations: Mapped[list] = mapped_column(JSON, default=list)
    # Deterministic grounding audit: which fact-bearing sentences were (not) supported by
    # the cited chunks.
    grounding_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class SupportTicket(Base):
    __tablename__ = "support_tickets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    shop_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    session_id: Mapped[str] = mapped_column(String(36), ForeignKey("customer_sessions.id"), nullable=False, index=True)
    order_no: Mapped[str | None] = mapped_column(String(80), nullable=True)
    ticket_type: Mapped[str] = mapped_column(String(40), default="human_handoff", nullable=False)  # human_handoff | refund_suggestion | complaint
    priority: Mapped[str] = mapped_column(String(20), default="normal", nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    suggested_action: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="open", nullable=False)  # open | approved | closed
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
