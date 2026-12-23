"""Workflow Engine management, execution history, node logs, triggers, and schedules."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.scheduler import report_scheduler
from app.core.security import CurrentUser, get_current_user, require_roles
from app.models.workflow import WorkflowNodeLog, WorkflowRun
from app.workflows.cs_workflow import run_customer_service_workflow
from app.workflows.daily_report_workflow import run_daily_report_workflow
from app.workflows.listing_workflow import run_product_listing_workflow

router = APIRouter(prefix="/workflows", tags=["workflows"])


class TriggerWorkflowRequest(BaseModel):
    payload: dict[str, Any] = {}
    idempotency_key: str | None = None


class ScheduleUpdateRequest(BaseModel):
    cron_expression: str
    enabled: bool = True


WORKFLOW_CATALOG = [
    {
        "workflow_type": "product_listing",
        "name": "工作流 A：商品智能上架",
        "phase": "Phase 1 (Active)",
        "nodes": [
            "validate_product_data",
            "generate_title_seo",
            "generate_description",
            "multilingual_localization",
            "compliance_check",
            "human_approval_gate",
        ],
    },
    {
        "workflow_type": "customer_service",
        "name": "工作流 B：RAG 智能客服",
        "phase": "Phase 1 (Active)",
        "nodes": [
            "ingest_and_security_scan",
            "classify_language_and_intent",
            "retrieve_knowledge_base",
            "deterministic_order_logistics_tools",
            "generate_grounded_reply",
            "confidence_and_risk_gate",
        ],
    },
    {
        "workflow_type": "daily_operation_report",
        "name": "工作流 C：自动经营日报",
        "phase": "Phase 1 (Active)",
        "nodes": [
            "collect_and_compute_deterministic_kpis",
            "ai_operation_insight",
            "save_and_dispatch_report",
        ],
    },
    {
        "workflow_type": "order_anomaly",
        "name": "工作流 D：异常订单自动化处理",
        "phase": "Phase 2 (Planned — Detection Skill Available)",
        "nodes": ["order_event", "detect_anomaly", "logistics_check", "suggest_action", "human_approval"],
    },
]


@router.get("")
def list_workflow_definitions(user: CurrentUser = Depends(get_current_user)):
    return WORKFLOW_CATALOG


@router.get("/runs")
def list_workflow_runs(
    workflow_type: str | None = None,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    stmt = select(WorkflowRun).where(WorkflowRun.tenant_id == user.tenant_id)
    if workflow_type:
        stmt = stmt.where(WorkflowRun.workflow_type == workflow_type)
    runs = db.scalars(stmt.order_by(WorkflowRun.created_at.desc()).limit(100)).all()
    return [
        {
            "id": r.id,
            "workflow_type": r.workflow_type,
            "trigger_source": r.trigger_source,
            "status": r.status,
            "current_node": r.current_node,
            "input_payload": r.input_payload,
            "output_payload": r.output_payload,
            "error_message": r.error_message,
            "retry_count": r.retry_count,
            "duration_ms": r.duration_ms,
            "created_at": r.created_at.isoformat(),
        }
        for r in runs
    ]


@router.get("/runs/{run_id}")
def get_workflow_run_detail(run_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    run = db.scalar(select(WorkflowRun).where(WorkflowRun.id == run_id, WorkflowRun.tenant_id == user.tenant_id))
    if run is None:
        raise HTTPException(status_code=404, detail="Workflow run not found")
    logs = db.scalars(
        select(WorkflowNodeLog)
        .where(WorkflowNodeLog.workflow_run_id == run.id)
        .order_by(WorkflowNodeLog.step_order.asc(), WorkflowNodeLog.created_at.asc())
    ).all()
    return {
        "id": run.id,
        "workflow_type": run.workflow_type,
        "status": run.status,
        "current_node": run.current_node,
        "input_payload": run.input_payload,
        "state_snapshot": run.state_snapshot,
        "output_payload": run.output_payload,
        "error_message": run.error_message,
        "duration_ms": run.duration_ms,
        "created_at": run.created_at.isoformat(),
        "node_logs": [
            {
                "id": n.id,
                "node_name": n.node_name,
                "step_order": n.step_order,
                "status": n.status,
                "input_json": n.input_json,
                "output_json": n.output_json,
                "error_message": n.error_message,
                "duration_ms": n.duration_ms,
                "created_at": n.created_at.isoformat(),
            }
            for n in logs
        ],
    }


@router.post("/{workflow_type}/trigger")
async def trigger_workflow(
    workflow_type: str,
    body: TriggerWorkflowRequest,
    user: CurrentUser = Depends(require_roles("admin", "reviewer", "operator", "cs_agent")),
    db: Session = Depends(get_db),
):
    p = body.payload
    if workflow_type in ("product_listing", "daily_operation_report") and user.role not in (
        "admin",
        "reviewer",
        "operator",
    ):
        raise HTTPException(
            status_code=403,
            detail=f"Role '{user.role}' cannot trigger operations/listing workflows",
        )
    if workflow_type == "product_listing":
        pid = p.get("product_id")
        if not pid:
            raise HTTPException(status_code=400, detail="payload.product_id is required")
        run = await run_product_listing_workflow(
            db,
            tenant_id=user.tenant_id,
            product_id=pid,
            actor_id=user.user_id,
            trigger_source="manual",
            idempotency_key=body.idempotency_key,
        )
        return {"workflow_run_id": run.id, "status": run.status, "output": run.output_payload}
    if workflow_type == "customer_service":
        sid = p.get("session_id")
        msg = p.get("message")
        if not sid or not msg:
            raise HTTPException(status_code=400, detail="payload.session_id and payload.message are required")
        run = await run_customer_service_workflow(
            db,
            tenant_id=user.tenant_id,
            session_id=sid,
            customer_message=msg,
            actor_id=user.user_id,
            trigger_source="manual",
            idempotency_key=body.idempotency_key,
        )
        return {"workflow_run_id": run.id, "status": run.status, "output": run.output_payload}
    if workflow_type == "daily_operation_report":
        shop_id = p.get("shop_id") or (user.shop_ids[0] if user.shop_ids else "")
        run = await run_daily_report_workflow(
            db,
            tenant_id=user.tenant_id,
            shop_id=shop_id,
            report_date_str=p.get("report_date"),
            base_currency=p.get("base_currency", "USD"),
            actor_id=user.user_id,
            trigger_source="manual",
            idempotency_key=body.idempotency_key,
        )
        return {"workflow_run_id": run.id, "status": run.status, "output": run.output_payload}
    raise HTTPException(status_code=400, detail=f"Workflow '{workflow_type}' is not runnable in Phase 1")


@router.get("/schedules/status")
def get_schedules(user: CurrentUser = Depends(get_current_user)):
    return report_scheduler.get_status()


@router.put("/schedules/daily-report")
def update_daily_report_schedule(
    body: ScheduleUpdateRequest,
    user: CurrentUser = Depends(require_roles("admin", "operator")),
):
    try:
        return report_scheduler.update_schedule(body.cron_expression, body.enabled)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
