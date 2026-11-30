"""Dashboard KPI summary and 7-day trend endpoints computed from persisted DB records."""

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user
from app.models.commerce import Order
from app.models.observability import AgentTrace, LlmCallLog
from app.models.product import ProductDraft
from app.models.support import CustomerSession
from app.models.tenant import Tenant
from app.models.workflow import ApprovalTask, WorkflowRun
from app.services.commerce_service import check_inventory_alerts
from app.services.finance_service import compute_daily_metrics

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/summary")
def dashboard_summary(
    shop_id: str | None = None,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    tenant = db.get(Tenant, user.tenant_id)
    base_currency = tenant.base_currency if tenant else "USD"
    today = datetime.now(UTC).date()
    today_metrics = compute_daily_metrics(
        db,
        tenant_id=user.tenant_id,
        shop_id=shop_id,
        target_date=today,
        base_currency=base_currency,
    )

    trend = []
    for offset in range(6, -1, -1):
        d = today - timedelta(days=offset)
        m = compute_daily_metrics(db, tenant_id=user.tenant_id, shop_id=shop_id, target_date=d, base_currency=base_currency)
        trend.append(
            {
                "date": d.isoformat(),
                "gross_revenue": m["gross_revenue"],
                "gross_profit": m["gross_profit"],
                "order_count": m["order_count"],
                "gross_margin_pct": m["gross_margin_pct"],
            }
        )

    pending_approvals = db.scalar(
        select(func.count(ApprovalTask.id)).where(
            ApprovalTask.tenant_id == user.tenant_id, ApprovalTask.status == "pending"
        )
    ) or 0
    total_products = db.scalar(
        select(func.count(ProductDraft.id)).where(ProductDraft.tenant_id == user.tenant_id)
    ) or 0
    total_orders = db.scalar(
        select(func.count(Order.id)).where(Order.tenant_id == user.tenant_id)
    ) or 0
    open_cs_sessions = db.scalar(
        select(func.count(CustomerSession.id)).where(
            CustomerSession.tenant_id == user.tenant_id, CustomerSession.status != "resolved"
        )
    ) or 0
    workflow_runs_total = db.scalar(
        select(func.count(WorkflowRun.id)).where(WorkflowRun.tenant_id == user.tenant_id)
    ) or 0
    workflow_runs_ok = db.scalar(
        select(func.count(WorkflowRun.id)).where(
            WorkflowRun.tenant_id == user.tenant_id,
            WorkflowRun.status.in_(["completed", "waiting_approval"]),
        )
    ) or 0

    total_tokens = db.scalar(
        select(func.sum(LlmCallLog.total_tokens)).where(LlmCallLog.tenant_id == user.tenant_id)
    ) or 0
    total_cost_usd = db.scalar(
        select(func.sum(LlmCallLog.cost_usd)).where(LlmCallLog.tenant_id == user.tenant_id)
    ) or 0.0

    inv = check_inventory_alerts(db, user.tenant_id, shop_id=shop_id)
    recent_traces = db.scalars(
        select(AgentTrace)
        .where(AgentTrace.tenant_id == user.tenant_id)
        .order_by(AgentTrace.created_at.desc())
        .limit(5)
    ).all()

    return {
        "data_mode": tenant.data_mode if tenant else "simulated",
        "base_currency": base_currency,
        "today": today_metrics,
        "trend_7d": trend,
        "counts": {
            "pending_approvals": int(pending_approvals),
            "total_products": int(total_products),
            "total_orders": int(total_orders),
            "open_cs_sessions": int(open_cs_sessions),
            "inventory_alerts": inv["alert_count"],
            "workflow_runs_total": int(workflow_runs_total),
            "workflow_success_rate_pct": round((workflow_runs_ok / workflow_runs_total) * 100, 1)
            if workflow_runs_total
            else 0.0,
        },
        "llm_usage": {
            "total_tokens": int(total_tokens),
            "total_cost_usd": round(float(total_cost_usd), 6),
        },
        "inventory_alerts": inv["alerts"][:5],
        "recent_traces": [
            {
                "id": t.id,
                "user_query": t.user_query,
                "detected_intent": t.detected_intent,
                "routed_agent": t.routed_agent,
                "status": t.status,
                "duration_ms": t.duration_ms,
                "created_at": t.created_at.isoformat(),
            }
            for t in recent_traces
        ],
    }
