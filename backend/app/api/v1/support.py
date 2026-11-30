"""Smart Customer Service workbench endpoints: sessions, RAG+Tool message processing, tickets."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user, require_roles
from app.models.support import CustomerMessage, CustomerSession, SupportTicket
from app.models.tenant import Shop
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
    )
    db.add(msg)
    if body.resolve_session:
        sess.status = "resolved"
    db.commit()
    return {"id": msg.id, "session_status": sess.status}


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
