"""Human-in-the-loop approval center endpoints."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user, require_roles
from app.models.workflow import ApprovalTask
from app.services.approval_service import decide_approval_task

router = APIRouter(prefix="/approvals", tags=["approvals"])


class ApprovalDecisionRequest(BaseModel):
    decision: str  # approved | rejected
    comment: str = ""


@router.get("")
def list_approvals(
    status: str | None = None,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    stmt = select(ApprovalTask).where(ApprovalTask.tenant_id == user.tenant_id)
    if status:
        stmt = stmt.where(ApprovalTask.status == status)
    rows = db.scalars(stmt.order_by(ApprovalTask.created_at.desc()).limit(100)).all()
    return [
        {
            "id": a.id,
            "workflow_run_id": a.workflow_run_id,
            "task_type": a.task_type,
            "entity_type": a.entity_type,
            "entity_id": a.entity_id,
            "title": a.title,
            "risk_level": a.risk_level,
            "summary": a.summary,
            "payload": a.payload_json,
            "status": a.status,
            "requested_by": a.requested_by,
            "decided_by": a.decided_by,
            "decision_comment": a.decision_comment,
            "decided_at": a.decided_at.isoformat() if a.decided_at else None,
            "created_at": a.created_at.isoformat(),
        }
        for a in rows
    ]


@router.post("/{approval_id}/decision")
def decide_approval(
    approval_id: str,
    body: ApprovalDecisionRequest,
    user: CurrentUser = Depends(require_roles("admin", "reviewer")),
    db: Session = Depends(get_db),
):
    try:
        task = decide_approval_task(
            db,
            user=user,
            approval_id=approval_id,
            decision=body.decision,
            comment=body.comment,
        )
        return {
            "id": task.id,
            "status": task.status,
            "decision_comment": task.decision_comment,
            "workflow_run_id": task.workflow_run_id,
            # Present for approved product_listing tasks: result of the post-approval
            # export step (file package only, never a faked platform publish).
            "post_approval_export": (task.payload_json or {}).get("post_approval_export"),
            # Present for approved support_ticket tasks: result of the post-approval
            # customer-reply delivery (honest delivery_status, never a faked send).
            "post_approval_delivery": (task.payload_json or {}).get("post_approval_delivery"),
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
