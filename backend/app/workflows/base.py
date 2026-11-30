"""Persistent stateful workflow engine & SSE event broker."""

import asyncio
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.workflow import WorkflowNodeLog, WorkflowRun


class EventStreamBroker:
    """In-process pub/sub for SSE live updates keyed by trace_id or workflow_run_id."""

    def __init__(self) -> None:
        self._subscribers: dict[str, list[asyncio.Queue[dict[str, Any]]]] = defaultdict(list)

    def subscribe(self, stream_key: str) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=200)
        self._subscribers[stream_key].append(q)
        return q

    def unsubscribe(self, stream_key: str, q: asyncio.Queue[dict[str, Any]]) -> None:
        subs = self._subscribers.get(stream_key, [])
        if q in subs:
            subs.remove(q)

    def publish(self, stream_key: str | None, event_type: str, data: dict[str, Any]) -> None:
        if not stream_key:
            return
        payload = {"event": event_type, "data": data}
        for q in list(self._subscribers.get(stream_key, [])):
            try:
                q.put_nowait(payload)
            except asyncio.QueueFull:
                pass


event_broker = EventStreamBroker()


def create_or_get_workflow_run(
    db: Session,
    *,
    tenant_id: str,
    shop_id: str | None,
    workflow_type: str,
    input_payload: dict[str, Any],
    trigger_source: str = "manual",
    created_by: str = "system",
    idempotency_key: str | None = None,
    trace_id: str | None = None,
) -> tuple[WorkflowRun, bool]:
    """Returns (workflow_run, is_existing_idempotent_hit)."""
    if idempotency_key:
        existing = db.scalar(
            select(WorkflowRun).where(
                WorkflowRun.tenant_id == tenant_id,
                WorkflowRun.idempotency_key == idempotency_key,
            )
        )
        if existing and existing.status in ("running", "waiting_approval", "completed"):
            return existing, True

    run = WorkflowRun(
        tenant_id=tenant_id,
        shop_id=shop_id,
        workflow_type=workflow_type,
        idempotency_key=idempotency_key,
        trigger_source=trigger_source,
        status="running",
        current_node="initialized",
        input_payload=input_payload,
        state_snapshot={},
        output_payload={},
        trace_id=trace_id,
        created_by=created_by,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return run, False


async def execute_workflow_node(
    db: Session,
    run: WorkflowRun,
    *,
    step_order: int,
    node_name: str,
    input_json: dict[str, Any],
    coro_fn: Callable[[], Awaitable[dict[str, Any]]],
    timeout_s: float = 60.0,
    retries: int = 1,
) -> dict[str, Any]:
    run.current_node = node_name
    db.commit()

    stream_keys = [k for k in (run.id, run.trace_id) if k]
    for sk in stream_keys:
        event_broker.publish(sk, "node_started", {"workflow_run_id": run.id, "node": node_name, "step": step_order})

    t0 = time.perf_counter()
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        try:
            output = await asyncio.wait_for(coro_fn(), timeout=timeout_s)
            duration_ms = int((time.perf_counter() - t0) * 1000)
            db.add(
                WorkflowNodeLog(
                    workflow_run_id=run.id,
                    tenant_id=run.tenant_id,
                    node_name=node_name,
                    step_order=step_order,
                    status="completed",
                    input_json=input_json,
                    output_json=output,
                    error_message="",
                    duration_ms=duration_ms,
                )
            )
            run.state_snapshot = {**run.state_snapshot, node_name: output}
            db.commit()
            for sk in stream_keys:
                event_broker.publish(
                    sk,
                    "node_completed",
                    {"workflow_run_id": run.id, "node": node_name, "step": step_order, "duration_ms": duration_ms, "output": output},
                )
            return output
        except Exception as exc:
            last_err = exc
            if attempt < retries:
                run.retry_count += 1
                db.commit()
                await asyncio.sleep(0.4 * (attempt + 1))

    duration_ms = int((time.perf_counter() - t0) * 1000)
    db.add(
        WorkflowNodeLog(
            workflow_run_id=run.id,
            tenant_id=run.tenant_id,
            node_name=node_name,
            step_order=step_order,
            status="failed",
            input_json=input_json,
            output_json={},
            error_message=str(last_err)[:1000],
            duration_ms=duration_ms,
        )
    )
    run.status = "failed"
    run.error_message = f"Node '{node_name}' failed: {last_err}"
    run.duration_ms += duration_ms
    db.commit()
    for sk in stream_keys:
        event_broker.publish(sk, "workflow_failed", {"workflow_run_id": run.id, "node": node_name, "error": str(last_err)})
    raise RuntimeError(run.error_message) from last_err
