"""Smart Customer Service workbench endpoints: sessions, RAG+Tool message processing, tickets."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user, require_roles
from app.models.support import CustomerMessage, CustomerSession, SupportTicket
from app.models.tenant import Shop
from app.models.workflow import ApprovalTask
from app.services.support_delivery_service import (
    deliver_reply,
    delivery_queue,
    latest_draft,
    process_due_retries,
)
from app.workflows.cs_workflow import run_customer_service_workflow

router = APIRouter(prefix="/support", tags=["support"])


class CreateSessionRequest(BaseModel):
    shop_id: str | None = None
    customer_name: str = "Demo Buyer"
    customer_email: str = ""
    channel: str = "shopify_inbox"
    order_no: str | None = None


class SendCustomerMessageRequest(BaseModel):
    message: str


class HumanReplyRequest(BaseModel):
    reply_text: str
    resolve_session: bool = False


@router.get("/sessions")
def list_sessions(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(CustomerSession)
        .where(CustomerSession.tenant_id == user.tenant_id)
        .order_by(CustomerSession.updated_at.desc())
    ).all()
    return [
        {
            "id": s.id,
            "customer_name": s.customer_name,
            "channel": s.channel,
            "detected_language": s.detected_language,
            "order_no": s.order_no,
            "status": s.status,
            "data_origin": s.data_origin,
            "updated_at": s.updated_at.isoformat(),
        }
        for s in rows
    ]


@router.post("/sessions")
def create_session(
    body: CreateSessionRequest,
    user: CurrentUser = Depends(require_roles("admin", "reviewer", "operator", "cs_agent")),
    db: Session = Depends(get_db),
):
    shop_id = body.shop_id or (user.shop_ids[0] if user.shop_ids else "")
    if not shop_id:
        shop = db.scalar(select(Shop).where(Shop.tenant_id == user.tenant_id))
        shop_id = shop.id if shop else ""
    sess = CustomerSession(
        tenant_id=user.tenant_id,
        shop_id=shop_id,
        customer_name=body.customer_name,
        customer_email=body.customer_email,
        channel=body.channel,
        order_no=body.order_no,
        data_origin="simulated",
    )
    db.add(sess)
    db.commit()
    db.refresh(sess)
    return {"id": sess.id, "customer_name": sess.customer_name, "order_no": sess.order_no, "status": sess.status}


@router.get("/sessions/{session_id}")
def get_session_detail(session_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    sess = db.scalar(
        select(CustomerSession).where(CustomerSession.id == session_id, CustomerSession.tenant_id == user.tenant_id)
    )
    if sess is None:
        raise HTTPException(status_code=404, detail="Session not found")
    msgs = db.scalars(
        select(CustomerMessage)
        .where(CustomerMessage.session_id == sess.id)
        .order_by(CustomerMessage.created_at.asc())
    ).all()
    tickets = db.scalars(
        select(SupportTicket)
        .where(SupportTicket.session_id == sess.id)
        .order_by(SupportTicket.created_at.desc())
    ).all()
    return {
        "session": {
            "id": sess.id,
            "customer_name": sess.customer_name,
            "channel": sess.channel,
            "detected_language": sess.detected_language,
            "order_no": sess.order_no,
            "status": sess.status,
            "data_origin": sess.data_origin,
        },
        "messages": [
            {
                "id": m.id,
                "sender": m.sender,
                "content": m.content,
                "language": m.language,
                "intent": m.intent,
                "confidence": m.confidence,
                "citations": m.citations_json,
                "tool_results": m.tool_results_json,
                "requires_human_handoff": m.requires_human_handoff,
                "handoff_reason": m.handoff_reason,
                "prompt_injection_flagged": m.prompt_injection_flagged,
                "workflow_run_id": m.workflow_run_id,
                # Delivery truth: an AI draft is not a customer-visible reply until this says
                # `sent`. `not_configured` / `in_workbench_only` mean the customer has not
                # received anything, and the UI must say so.
                "delivery_status": m.delivery_status,
                "delivery_channel": m.delivery_channel,
                "delivery_note": m.delivery_note,
                "delivered_at": m.delivered_at.isoformat() if m.delivered_at else None,
                "delivery_attempts": m.delivery_attempts,
                "next_retry_at": m.next_retry_at.isoformat() if m.next_retry_at else None,
                "last_delivery_error": m.last_delivery_error,
                "citation_mode": m.citation_mode,
                "unverified_citations": m.unverified_citations,
                "grounding": m.grounding_json or {},
                "answerability": (m.grounding_json or {}).get("answerability"),
                "evidence_gap": (m.grounding_json or {}).get("evidence_gap", ""),
                "reference_candidates": (m.grounding_json or {}).get("reference_candidates", []),
                "created_at": m.created_at.isoformat(),
            }
            for m in msgs
        ],
        "tickets": [
            {
                "id": t.id,
                "ticket_type": t.ticket_type,
                "priority": t.priority,
                "summary": t.summary,
                "suggested_action": t.suggested_action,
                "status": t.status,
                "created_at": t.created_at.isoformat(),
            }
            for t in tickets
        ],
    }


@router.post("/sessions/{session_id}/messages")
async def post_customer_message(
    session_id: str,
    body: SendCustomerMessageRequest,
    user: CurrentUser = Depends(require_roles("admin", "reviewer", "operator", "cs_agent")),
    db: Session = Depends(get_db),
):
    try:
        run = await run_customer_service_workflow(
            db,
            tenant_id=user.tenant_id,
            session_id=session_id,
            customer_message=body.message,
            actor_id=user.user_id,
            trigger_source="manual",
        )
        return {"workflow_run_id": run.id, "status": run.status, "output": run.output_payload}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/sessions/{session_id}/reply-manual")
def send_human_reply(
    session_id: str,
    body: HumanReplyRequest,
    user: CurrentUser = Depends(require_roles("admin", "reviewer", "cs_agent")),
    db: Session = Depends(get_db),
):
    sess = db.scalar(
        select(CustomerSession).where(CustomerSession.id == session_id, CustomerSession.tenant_id == user.tenant_id)
    )
    if sess is None:
        raise HTTPException(status_code=404, detail="Session not found")
    msg = CustomerMessage(
        tenant_id=user.tenant_id,
        session_id=sess.id,
        sender="human_agent",
        content=body.reply_text,
        language=sess.detected_language,
        delivery_status="draft",
    )
    db.add(msg)
    db.flush()
    # A human reply obeys the same delivery reality as an AI reply: without a configured
    # channel it is stored in the workbench and reported as not delivered.
    delivery = deliver_reply(
        db, tenant_id=user.tenant_id, message=msg, session=sess, actor_id=user.user_id
    )
    if body.resolve_session:
        sess.status = "resolved"
        db.commit()
    return {"id": msg.id, "session_status": sess.status, "delivery": delivery}


@router.post("/sessions/{session_id}/deliver")
def deliver_latest_draft(
    session_id: str,
    user: CurrentUser = Depends(require_roles("admin", "reviewer", "operator", "cs_agent")),
    db: Session = Depends(get_db),
):
    """Send the newest AI draft of this session (manual retry after the channel is fixed)."""
    sess = db.scalar(
        select(CustomerSession).where(CustomerSession.id == session_id, CustomerSession.tenant_id == user.tenant_id)
    )
    if sess is None:
        raise HTTPException(status_code=404, detail="Session not found")
    msg = latest_draft(db, tenant_id=user.tenant_id, session_id=sess.id)
    if msg is None:
        raise HTTPException(status_code=404, detail="No AI draft reply in this session")
    if msg.requires_human_handoff:
        if msg.workflow_run_id:
            task = db.scalar(
                select(ApprovalTask)
                .where(
                    ApprovalTask.tenant_id == user.tenant_id,
                    ApprovalTask.entity_type == "support_ticket",
                    ApprovalTask.workflow_run_id == msg.workflow_run_id,
                )
                .order_by(ApprovalTask.created_at.desc())
            )
        else:
            candidates = db.scalars(
                select(ApprovalTask)
                .where(
                    ApprovalTask.tenant_id == user.tenant_id,
                    ApprovalTask.entity_type == "support_ticket",
                )
                .order_by(ApprovalTask.created_at.desc())
            ).all()
            task = next(
                (t for t in candidates if (t.payload_json or {}).get("session_id") == sess.id),
                None,
            )
        if task is None or task.status != "approved":
            approval_state = task.status if task is not None else "missing"
            raise HTTPException(
                status_code=403,
                detail=(
                    f"该 AI 草稿触发了人工接管门禁，必须先由 reviewer/admin 审批通过才能投递"
                    f"（当前审批状态：{approval_state}）"
                ),
            )
    info = deliver_reply(
        db, tenant_id=user.tenant_id, message=msg, session=sess, actor_id=user.user_id
    )
    return info


@router.post("/sessions/{session_id}/close")
def close_session(
    session_id: str,
    user: CurrentUser = Depends(require_roles("admin", "reviewer", "operator", "cs_agent")),
    db: Session = Depends(get_db),
):
    sess = db.scalar(
        select(CustomerSession).where(CustomerSession.id == session_id, CustomerSession.tenant_id == user.tenant_id)
    )
    if sess is None:
        raise HTTPException(status_code=404, detail="Session not found")
    sess.status = "resolved"
    for ticket in db.scalars(
        select(SupportTicket).where(
            SupportTicket.session_id == sess.id,
            SupportTicket.tenant_id == user.tenant_id,
            SupportTicket.status == "open",
        )
    ).all():
        ticket.status = "closed"
    db.commit()
    return {"id": sess.id, "status": sess.status}


@router.get("/deliveries/queue")
def list_delivery_queue(
    limit: int = 100,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Replies still blocked by a missing channel integration (or exhausted retries)."""
    return delivery_queue(db, tenant_id=user.tenant_id, limit=min(limit, 500))


@router.post("/deliveries/process-due")
def process_due_deliveries(
    limit: int = 50,
    user: CurrentUser = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
):
    """Manually drain the retry queue (the scheduler also runs this every minute)."""
    return process_due_retries(
        db, tenant_id=user.tenant_id, limit=min(limit, 200), actor_id=user.user_id
    )


@router.get("/tickets")
def list_tickets(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(SupportTicket)
        .where(SupportTicket.tenant_id == user.tenant_id)
        .order_by(SupportTicket.created_at.desc())
    ).all()
    return [
        {
            "id": t.id,
            "session_id": t.session_id,
            "order_no": t.order_no,
            "ticket_type": t.ticket_type,
            "priority": t.priority,
            "summary": t.summary,
            "suggested_action": t.suggested_action,
            "status": t.status,
            "created_at": t.created_at.isoformat(),
        }
        for t in rows
    ]
