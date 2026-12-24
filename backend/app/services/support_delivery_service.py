"""The last mile of Workflow B: turning an `ai_draft` into a customer-visible message.

Before this module existed, the CS workflow stored drafts and created approval tasks, but
nothing ever delivered the reply: approving a support ticket only flipped the approval row,
the ticket stayed `open`, the session stayed `escalated`, and the customer received nothing.

Hard rule (AGENTS.md §1): a channel without verified enterprise credentials must report
`not_configured`. We never claim a reply was delivered to a customer when no integration
exists. `sent` is only reachable through a real adapter call that returns success.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.stubs import UnconfiguredPlatformAdapter, get_reserved_adapters
from app.core.config import get_settings
from app.models.observability import AuditLog
from app.models.support import CustomerMessage, CustomerSession

# Which platform integration would carry the reply for each session channel.
CHANNEL_PROVIDER: dict[str, str | None] = {
    "shopify_inbox": "shopify",
    "amazon_messages": "amazon_sp_api",
    "tiktok_inbox": "tiktok_shop",
    "tiktok_im": "tiktok_shop",
    "ebay_messages": "ebay",
    # Station-internal channels have no external transport at all.
    "web_widget": None,
    "console_simulated": None,
    "internal": None,
}

DELIVERED = "sent"
NOT_CONFIGURED = "not_configured"
WORKBENCH_ONLY = "in_workbench_only"
ABANDONED = "abandoned"


def _backoff_seconds(attempts: int) -> int:
    """Exponential backoff, capped. attempt 1 -> base, 2 -> 2*base, ... capped."""
    settings = get_settings()
    raw = settings.cs_delivery_retry_base_seconds * (2 ** max(0, attempts - 1))
    return int(min(raw, settings.cs_delivery_retry_max_seconds))


def _schedule_retry(message: CustomerMessage, *, error: str) -> None:
    """Record a failed attempt and either schedule the next try or give up explicitly."""
    settings = get_settings()
    message.delivery_attempts = (message.delivery_attempts or 0) + 1
    message.last_delivery_error = error[:500]

    if message.delivery_attempts >= settings.cs_delivery_max_attempts:
        message.delivery_status = ABANDONED
        message.next_retry_at = None
        message.delivery_note = (
            f"{message.delivery_note} | 已重试 {message.delivery_attempts} 次仍未送达，"
            "转为 abandoned：需人工处理平台接入后手动重投"
        )[:500]
        return

    delay = _backoff_seconds(message.delivery_attempts)
    message.next_retry_at = datetime.now(UTC) + timedelta(seconds=delay)
    message.delivery_note = (
        f"{message.delivery_note} | 第 {message.delivery_attempts} 次投递失败，{delay}s 后自动重试"
    )[:500]


def _adapter_for(provider_id: str) -> UnconfiguredPlatformAdapter | None:
    for adapter in get_reserved_adapters():
        if adapter.provider_id == provider_id:
            return adapter
    return None


def deliver_reply(
    db: Session,
    *,
    tenant_id: str,
    message: CustomerMessage,
    session: CustomerSession,
    actor_id: str | None,
    approval_id: str | None = None,
) -> dict[str, Any]:
    """Attempt delivery of one AI draft and record the truthful outcome.

    Returns a dict with `delivery_status`, `channel`, `note`, and `message_id`. The caller
    must surface `delivery_status` to the UI: `not_configured` means the customer has not
    seen the reply, even though the AI work is done.
    """
    channel = (session.channel or "web_widget").strip()
    message.delivery_channel = channel
    status: str
    note: str

    provider_id = CHANNEL_PROVIDER.get(channel, "__unknown__")
    if provider_id == "__unknown__":
        status = NOT_CONFIGURED
        note = f"未知渠道 '{channel}'：没有对应的投递集成，回复仅保存在工作台，客户未收到。"
    elif provider_id is None:
        status = WORKBENCH_ONLY
        note = f"渠道 '{channel}' 为站内/模拟渠道，没有外部投递通道；回复保存在工作台，客户未收到。"
    else:
        adapter = _adapter_for(provider_id)
        if adapter is None:
            status = NOT_CONFIGURED
            note = f"渠道 '{channel}' 需要 '{provider_id}' 集成，但该适配器不存在。"
        else:
            try:
                adapter.send_customer_message(
                    tenant_id=tenant_id,
                    session_ref=session.id,
                    text=message.content,
                )
                status = DELIVERED
                note = f"已通过 '{provider_id}' 投递。"
            except RuntimeError as exc:
                status = NOT_CONFIGURED
                note = (
                    f"渠道 '{channel}' 需接入 '{provider_id}'（{', '.join(adapter.required_credentials)}）："
                    f"{exc}"
                )

    message.delivery_status = status
    if status == DELIVERED:
        message.delivered_at = datetime.now(UTC)
        message.next_retry_at = None
        message.last_delivery_error = ""
    else:
        message.delivered_at = None
        if status == NOT_CONFIGURED:
            # Only channels that *could* work later are retried; a station-internal
            # channel has no external transport, so retrying it would be pointless noise.
            message.delivery_note = note[:400]
            _schedule_retry(message, error=note)
        else:
            message.delivery_note = note[:500]

    # The session only reflects "customer is waiting for us" when delivery actually happened.
    if status == DELIVERED:
        session.status = "awaiting_customer"
    elif session.status != "resolved":
        session.status = "pending_delivery"

    db.add(
        AuditLog(
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="cs_reply_delivered" if status == DELIVERED else "cs_reply_delivery_blocked",
            resource_type="customer_message",
            resource_id=message.id,
            risk_flag="normal" if status == DELIVERED else "medium",
            details_json={
                "session_id": session.id,
                "channel": channel,
                "delivery_status": status,
                "approval_id": approval_id,
                "note": note,
            },
        )
    )
    db.commit()

    return {
        "message_id": message.id,
        "session_id": session.id,
        "channel": channel,
        "delivery_status": message.delivery_status,
        "delivered_at": message.delivered_at.isoformat() if message.delivered_at else None,
        "note": note,
        "approval_id": approval_id,
        "delivered_to_customer": message.delivery_status == DELIVERED,
        "delivery_attempts": message.delivery_attempts,
        "next_retry_at": message.next_retry_at.isoformat() if message.next_retry_at else None,
        "abandoned": message.delivery_status == ABANDONED,
    }


def due_retries(
    db: Session, *, tenant_id: str | None = None, limit: int = 50
) -> list[CustomerMessage]:
    """Replies whose next retry time has passed and that could still succeed."""
    now = datetime.now(UTC)
    stmt = (
        select(CustomerMessage)
        .where(
            CustomerMessage.delivery_status == NOT_CONFIGURED,
            CustomerMessage.next_retry_at.is_not(None),
            CustomerMessage.next_retry_at <= now,
        )
        .order_by(CustomerMessage.next_retry_at.asc())
        .limit(limit)
    )
    if tenant_id:
        stmt = stmt.where(CustomerMessage.tenant_id == tenant_id)
    return list(db.scalars(stmt).all())


def delivery_queue(db: Session, *, tenant_id: str, limit: int = 100) -> list[dict[str, Any]]:
    """Operator view of pending/abandoned deliveries for one tenant."""
    rows = db.scalars(
        select(CustomerMessage)
        .where(
            CustomerMessage.tenant_id == tenant_id,
            CustomerMessage.delivery_status.in_([NOT_CONFIGURED, ABANDONED]),
        )
        .order_by(CustomerMessage.next_retry_at.asc().nulls_last())
        .limit(limit)
    ).all()
    return [
        {
            "message_id": m.id,
            "session_id": m.session_id,
            "delivery_status": m.delivery_status,
            "delivery_channel": m.delivery_channel,
            "delivery_attempts": m.delivery_attempts,
            "next_retry_at": m.next_retry_at.isoformat() if m.next_retry_at else None,
            "last_delivery_error": m.last_delivery_error,
            "created_at": m.created_at.isoformat(),
        }
        for m in rows
    ]


def process_due_retries(
    db: Session, *, tenant_id: str | None = None, limit: int = 50, actor_id: str = "scheduler"
) -> dict[str, Any]:
    """Retry every due reply once. Safe to call repeatedly; each row is independently audited."""
    rows = due_retries(db, tenant_id=tenant_id, limit=limit)
    stats: dict[str, Any] = {
        "due": len(rows),
        "sent": 0,
        "still_blocked": 0,
        "abandoned": 0,
        "skipped": 0,
    }
    for message in rows:
        session = db.get(CustomerSession, message.session_id)
        if session is None or session.tenant_id != message.tenant_id:
            stats["skipped"] += 1
            continue
        info = deliver_reply(
            db,
            tenant_id=message.tenant_id,
            message=message,
            session=session,
            actor_id=actor_id,
        )
        if info["delivery_status"] == DELIVERED:
            stats["sent"] += 1
        elif info["delivery_status"] == ABANDONED:
            stats["abandoned"] += 1
        else:
            stats["still_blocked"] += 1
    return stats


def latest_draft(
    db: Session,
    *,
    tenant_id: str,
    session_id: str,
    workflow_run_id: str | None = None,
) -> CustomerMessage | None:
    """Most recent AI draft of a session (optionally scoped to one workflow run)."""
    stmt = select(CustomerMessage).where(
        CustomerMessage.tenant_id == tenant_id,
        CustomerMessage.session_id == session_id,
        CustomerMessage.sender == "ai_draft",
    )
    if workflow_run_id:
        stmt = stmt.where(CustomerMessage.workflow_run_id == workflow_run_id)
    return db.scalar(stmt.order_by(CustomerMessage.created_at.desc()))
