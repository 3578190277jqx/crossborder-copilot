"""AI Agent Workbench execution and SSE real-time stream endpoints."""

import asyncio
import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session
from sse_starlette.sse import EventSourceResponse

from app.agents.orchestrator import orchestrator
from app.core.database import SessionLocal, get_db
from app.core.security import CurrentUser, get_current_user
from app.models.observability import AgentSpan, AgentTrace
from app.workflows.base import event_broker

router = APIRouter(prefix="/agent", tags=["agent"])


class AgentRunRequest(BaseModel):
    query: str
    shop_id: str | None = None
    context_params: dict[str, Any] = {}


@router.post("/run")
async def run_agent_sync(
    body: AgentRunRequest,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if user.role == "viewer":
        raise HTTPException(status_code=403, detail="Viewer role is read-only")
    try:
        trace = await orchestrator.run_task(
            db=db,
            user=user,
            query=body.query,
            shop_id=body.shop_id,
            context_params=body.context_params,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    spans = db.scalars(
        select(AgentSpan).where(AgentSpan.trace_id == trace.id).order_by(AgentSpan.created_at.asc())
    ).all()
    return {
        "trace_id": trace.id,
        "status": trace.status,
        "detected_intent": trace.detected_intent,
        "routed_agent": trace.routed_agent,
        "plan": trace.plan_json,
        "final_output": trace.final_output,
        "error_message": trace.error_message,
        "total_tokens": trace.total_tokens,
        "total_cost_usd": trace.total_cost_usd,
        "duration_ms": trace.duration_ms,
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
    }


@router.post("/run-async")
async def run_agent_async(
    body: AgentRunRequest,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if user.role == "viewer":
        raise HTTPException(status_code=403, detail="Viewer role is read-only")

    # Pre-create trace_id so frontend can subscribe via SSE immediately
    pre_trace = AgentTrace(
        tenant_id=user.tenant_id,
        shop_id=body.shop_id,
        user_id=user.user_id,
        user_query=body.query,
        status="queued",
    )
    db.add(pre_trace)
    db.commit()
    db.refresh(pre_trace)

    async def _bg():
        bg_db = SessionLocal()
        try:
            await orchestrator.run_task(
                db=bg_db,
                user=user,
                query=body.query,
                shop_id=body.shop_id,
                context_params=body.context_params,
                existing_trace_id=pre_trace.id,
            )
        except PermissionError:
            # Trace status & SSE failure event already published by orchestrator
            pass
        finally:
            bg_db.close()

    asyncio.create_task(_bg())
    return {"trace_id": pre_trace.id, "status": "queued"}


@router.get("/runs/{trace_id}/stream")
async def stream_agent_run(trace_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    trace = db.scalar(select(AgentTrace).where(AgentTrace.id == trace_id, AgentTrace.tenant_id == user.tenant_id))
    if trace is None:
        raise HTTPException(status_code=404, detail="Trace not found")

    q = event_broker.subscribe(trace_id)

    async def event_gen():
        try:
            # Emit current trace state immediately
            yield {
                "event": "snapshot",
                "data": json.dumps(
                    {
                        "trace_id": trace.id,
                        "status": trace.status,
                        "detected_intent": trace.detected_intent,
                        "routed_agent": trace.routed_agent,
                        "final_output": trace.final_output,
                    },
                    ensure_ascii=False,
                ),
            }
            if trace.status in ("completed", "failed", "waiting_approval"):
                return
            while True:
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=25.0)
                    yield {"event": msg["event"], "data": json.dumps(msg["data"], ensure_ascii=False)}
                    if msg["event"] in ("trace_completed", "trace_failed", "waiting_approval"):
                        break
                except TimeoutError:
                    yield {"event": "heartbeat", "data": "{}"}
        finally:
            event_broker.unsubscribe(trace_id, q)

    return EventSourceResponse(event_gen())
