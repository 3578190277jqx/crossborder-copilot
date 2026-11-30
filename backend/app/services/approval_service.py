"""Human-in-the-loop approval creation, decision handling, audit logging, and workflow resumption."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import CurrentUser
from app.models.observability import AuditLog
from app.models.product import ProductDraft
from app.models.support import SupportTicket
from app.models.workflow import ApprovalTask, WorkflowRun


def create_approval_task(
    db: Session,
    *,
    tenant_id: str,
    shop_id: str | None,
    workflow_run_id: str | None,
    task_type: str,
    entity_type: str,
    entity_id: str,
    title: str,
    risk_level: str,
    summary: str,
    payload_json: dict[str, Any],
    requested_by: str,
) -> ApprovalTask:
    task = ApprovalTask(
        tenant_id=tenant_id,
        shop_id=shop_id,
        workflow_run_id=workflow_run_id,
        task_type=task_type,
        entity_type=entity_type,
        entity_id=entity_id,
        title=title,
        risk_level=risk_level,
        summary=summary,
        payload_json=payload_json,
        status="pending",
        requested_by=requested_by,
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


def decide_approval_task(
    db: Session,
    *,
    user: CurrentUser,
    approval_id: str,
    decision: str,
    comment: str = "",
) -> ApprovalTask:
    if decision not in ("approved", "rejected"):
        raise ValueError("Decision must be 'approved' or 'rejected'")

    task = db.scalar(
        select(ApprovalTask).where(ApprovalTask.id == approval_id, ApprovalTask.tenant_id == user.tenant_id)
    )
    if task is None:
        raise ValueError("Approval task not found")
    if task.status != "pending":
        raise ValueError(f"Approval task already decided ({task.status})")

    task.status = decision
    task.decided_by = user.user_id
    task.decision_comment = comment
    task.decided_at = datetime.now(UTC)

    # Update linked entity state
    if task.entity_type == "product_draft":
        prod = db.get(ProductDraft, task.entity_id)
        if prod and prod.tenant_id == user.tenant_id:
            prod.status = "approved" if decision == "approved" else "rejected"
    elif task.entity_type == "support_ticket":
        ticket = db.get(SupportTicket, task.entity_id)
        if ticket and ticket.tenant_id == user.tenant_id:
            ticket.status = "approved" if decision == "approved" else "closed"

    # Update workflow run state if paused on this approval
    if task.workflow_run_id:
        wf = db.get(WorkflowRun, task.workflow_run_id)
        if wf and wf.tenant_id == user.tenant_id and wf.status == "waiting_approval":
            wf.status = "completed" if decision == "approved" else "cancelled"
            wf.current_node = f"human_decision:{decision}"
            wf.output_payload = {
                **wf.output_payload,
                "approval_id": task.id,
                "approval_decision": decision,
                "decision_comment": comment,
                "decided_by": user.email,
            }

    db.add(
        AuditLog(
            tenant_id=user.tenant_id,
            actor_id=user.user_id,
            action=f"approval_{decision}",
            resource_type=task.entity_type,
            resource_id=task.entity_id,
            risk_flag="normal" if decision == "approved" else "medium",
            details_json={"approval_id": task.id, "task_type": task.task_type, "comment": comment},
        )
    )
    db.commit()
    db.refresh(task)
    return task
