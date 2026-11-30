"""Human-in-the-loop approval creation, decision handling, audit logging, and workflow resumption."""

import time
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import CurrentUser
from app.models.observability import AuditLog
from app.models.product import ProductDraft
from app.models.support import CustomerSession, SupportTicket
from app.models.workflow import ApprovalTask, WorkflowNodeLog, WorkflowRun
from app.services.support_delivery_service import deliver_reply, latest_draft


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
        if decision == "rejected":
            # Rejected draft goes back to the human workbench instead of leaving the
            # customer stranded in an "escalated" session nobody owns.
            sess_id = (task.payload_json or {}).get("session_id")
            sess = db.get(CustomerSession, sess_id) if sess_id else None
            if sess and sess.tenant_id == user.tenant_id and sess.status != "resolved":
                sess.status = "open"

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

    # Close the HITL loop: an approved listing task must actually produce its export
    # package. Previously the run was merely marked completed and the user had to click
    # "export" manually, which contradicted WORKFLOW_DESIGN.md §2 and made the approval
    # gate a half-loop. The export result is persisted as workflow node #7 so the whole
    # chain stays auditable (and never fakes a platform publish).
    if (
        decision == "approved"
        and task.task_type == "product_listing_publish"
        and task.entity_type == "product_draft"
    ):
        export_info = _export_after_approval(db, task=task, user=user)
        task.payload_json = {**(task.payload_json or {}), "post_approval_export": export_info}
        db.commit()

    # Same closed-loop requirement for Workflow B: an approved CS reply must actually be
    # handed to a delivery channel (or explicitly reported as not_configured). Before this,
    # approving a support ticket flipped the approval row and the draft was never sent.
    if (
        decision == "approved"
        and task.task_type in ("human_handoff", "refund_suggestion", "complaint")
        and task.entity_type == "support_ticket"
    ):
        delivery_info = _deliver_after_approval(db, task=task, user=user)
        task.payload_json = {**(task.payload_json or {}), "post_approval_delivery": delivery_info}
        db.commit()

    db.refresh(task)
    return task


def _deliver_after_approval(db: Session, *, task: ApprovalTask, user: CurrentUser) -> dict[str, Any]:
    """Deliver the AI draft that this approval unlocked, recording the honest outcome."""
    payload = task.payload_json or {}
    session_id = payload.get("session_id")
    session = db.get(CustomerSession, session_id) if session_id else None
    if session is None or session.tenant_id != user.tenant_id:
        return {"delivery_status": "skipped", "note": "customer session not found in tenant"}

    message = latest_draft(
        db,
        tenant_id=user.tenant_id,
        session_id=session.id,
        workflow_run_id=task.workflow_run_id,
    )
    if message is None:
        return {"delivery_status": "skipped", "note": "no AI draft found for this workflow run"}

    info = deliver_reply(
        db,
        tenant_id=user.tenant_id,
        message=message,
        session=session,
        actor_id=user.user_id,
        approval_id=task.id,
    )

    if task.workflow_run_id:
        wf = db.get(WorkflowRun, task.workflow_run_id)
        if wf and wf.tenant_id == user.tenant_id:
            db.add(
                WorkflowNodeLog(
                    tenant_id=user.tenant_id,
                    workflow_run_id=wf.id,
                    node_name="deliver_approved_reply",
                    step_order=8,
                    status="completed",
                    output_json=info,
                    duration_ms=0,
                )
            )
            wf.output_payload = {**(wf.output_payload or {}), "post_approval_delivery": info}
            db.commit()
    return info


def _export_after_approval(db: Session, *, task: ApprovalTask, user: CurrentUser) -> dict[str, Any]:
    """Run the post-approval export step and record it as a workflow node log."""
    from app.services.product_service import export_approved_product  # local import: avoid import cycle

    started = time.perf_counter()
    try:
        exp = export_approved_product(
            db,
            tenant_id=user.tenant_id,
            product_id=task.entity_id,
            export_format="csv",
            actor_id=user.user_id,
        )
        info: dict[str, Any] = {
            "status": "exported",
            "export_id": exp.id,
            "export_format": exp.export_format,
            "delivery_status": exp.delivery_status,
            "file_path": exp.file_path,
        }
        node_status = "completed"
        error_message = ""
    except Exception as exc:  # noqa: BLE001 - surfaced to the operator verbatim
        info = {"status": "export_failed", "error": str(exc)}
        node_status = "failed"
        error_message = str(exc)[:1000]

    if task.workflow_run_id:
        db.add(
            WorkflowNodeLog(
                workflow_run_id=task.workflow_run_id,
                tenant_id=user.tenant_id,
                node_name="export_listing_package",
                step_order=7,
                status=node_status,
                input_json={"product_id": task.entity_id, "export_format": "csv", "triggered_by": "approval_decision"},
                output_json=info,
                error_message=error_message,
                duration_ms=int((time.perf_counter() - started) * 1000),
            )
        )
        wf = db.get(WorkflowRun, task.workflow_run_id)
        if wf and wf.tenant_id == user.tenant_id:
            wf.output_payload = {**(wf.output_payload or {}), "post_approval_export": info}
    db.commit()
    return info
