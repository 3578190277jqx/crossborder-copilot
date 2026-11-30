"""Observability: Agent execution traces, spans, LLM token/cost analytics, and security audit logs."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user
from app.models.observability import AgentSpan, AgentTrace, AuditLog, LlmCallLog
from app.models.workflow import WorkflowRun

router = APIRouter(tags=["observability"])


@router.get("/traces")
def list_traces(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(AgentTrace).where(AgentTrace.tenant_id == user.tenant_id).order_by(AgentTrace.created_at.desc()).limit(100)
    ).all()
    return [
        {
            "id": t.id,
            "user_query": t.user_query,
            "detected_intent": t.detected_intent,
            "routed_agent": t.routed_agent,
            "status": t.status,
            "plan": t.plan_json,
            "total_tokens": t.total_tokens,
            "total_cost_usd": t.total_cost_usd,
            "duration_ms": t.duration_ms,
            "error_message": t.error_message,
            "created_at": t.created_at.isoformat(),
        }
        for t in rows
    ]


@router.get("/traces/metrics/summary")
def observability_summary(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    total_calls = db.scalar(select(func.count(LlmCallLog.id)).where(LlmCallLog.tenant_id == user.tenant_id)) or 0
    total_tokens = db.scalar(select(func.sum(LlmCallLog.total_tokens)).where(LlmCallLog.tenant_id == user.tenant_id)) or 0
    total_cost = db.scalar(select(func.sum(LlmCallLog.cost_usd)).where(LlmCallLog.tenant_id == user.tenant_id)) or 0.0
    avg_llm_ms = db.scalar(select(func.avg(LlmCallLog.latency_ms)).where(LlmCallLog.tenant_id == user.tenant_id)) or 0.0

    wf_rows = db.scalars(select(WorkflowRun).where(WorkflowRun.tenant_id == user.tenant_id)).all()
    wf_ok = sum(1 for w in wf_rows if w.status in ("completed", "waiting_approval"))
    avg_wf_ms = round(sum(w.duration_ms for w in wf_rows) / len(wf_rows), 1) if wf_rows else 0.0

    llm_logs = db.scalars(
        select(LlmCallLog).where(LlmCallLog.tenant_id == user.tenant_id).order_by(LlmCallLog.created_at.desc()).limit(50)
    ).all()

    return {
        "llm_total_calls": int(total_calls),
        "llm_total_tokens": int(total_tokens),
        "llm_total_cost_usd": round(float(total_cost), 6),
        "llm_avg_latency_ms": round(float(avg_llm_ms), 1),
        "workflow_total_runs": len(wf_rows),
        "workflow_success_rate_pct": round((wf_ok / len(wf_rows)) * 100, 1) if wf_rows else 0.0,
        "workflow_avg_duration_ms": avg_wf_ms,
        "recent_llm_calls": [
            {
                "id": l.id,
                "provider": l.provider,
                "model": l.model,
                "call_type": l.call_type,
                "total_tokens": l.total_tokens,
                "cost_usd": l.cost_usd,
                "latency_ms": l.latency_ms,
                "status": l.status,
                "error_message": l.error_message,
                "created_at": l.created_at.isoformat(),
            }
            for l in llm_logs
        ],
    }


@router.get("/traces/{trace_id}")
def get_trace_detail(trace_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    t = db.scalar(select(AgentTrace).where(AgentTrace.id == trace_id, AgentTrace.tenant_id == user.tenant_id))
    if t is None:
        raise HTTPException(status_code=404, detail="Trace not found")
    spans = db.scalars(select(AgentSpan).where(AgentSpan.trace_id == t.id).order_by(AgentSpan.created_at.asc())).all()
    llm_calls = db.scalars(select(LlmCallLog).where(LlmCallLog.trace_id == t.id).order_by(LlmCallLog.created_at.asc())).all()
    return {
        "trace": {
            "id": t.id,
            "user_query": t.user_query,
            "detected_intent": t.detected_intent,
            "routed_agent": t.routed_agent,
            "status": t.status,
            "plan": t.plan_json,
            "final_output": t.final_output,
            "total_tokens": t.total_tokens,
            "total_cost_usd": t.total_cost_usd,
            "duration_ms": t.duration_ms,
            "error_message": t.error_message,
            "created_at": t.created_at.isoformat(),
        },
        "spans": [
            {
                "id": s.id,
                "span_type": s.span_type,
                "name": s.name,
                "status": s.status,
                "input": s.input_json,
                "output": s.output_json,
                "duration_ms": s.duration_ms,
            }
            for s in spans
        ],
        "llm_calls": [
            {
                "id": l.id,
                "provider": l.provider,
                "model": l.model,
                "call_type": l.call_type,
                "prompt_tokens": l.prompt_tokens,
                "completion_tokens": l.completion_tokens,
                "total_tokens": l.total_tokens,
                "cost_usd": l.cost_usd,
                "latency_ms": l.latency_ms,
                "status": l.status,
            }
            for l in llm_calls
        ],
    }


@router.get("/audit-logs")
def list_audit_logs(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(AuditLog).where(AuditLog.tenant_id == user.tenant_id).order_by(AuditLog.created_at.desc()).limit(100)
    ).all()
    return [
        {
            "id": a.id,
            "actor_id": a.actor_id,
            "action": a.action,
            "resource_type": a.resource_type,
            "resource_id": a.resource_id,
            "risk_flag": a.risk_flag,
            "details": a.details_json,
            "created_at": a.created_at.isoformat(),
        }
        for a in rows
    ]
