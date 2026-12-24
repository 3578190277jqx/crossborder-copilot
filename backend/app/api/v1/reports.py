"""Daily operation reports endpoints."""

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user, require_roles
from app.models.commerce import DailyReport
from app.models.tenant import Shop
from app.services.report_service import (
    process_due_report_dispatches,
    redispatch_report,
    validate_report_webhook,
)
from app.workflows.daily_report_workflow import run_daily_report_workflow

router = APIRouter(prefix="/reports", tags=["reports"])


class GenerateReportRequest(BaseModel):
    shop_id: str | None = None
    report_date: str | None = None
    base_currency: str = "USD"
    webhook_url: str = ""


def _serialize(r: DailyReport) -> dict:
    return {
        "id": r.id,
        "shop_id": r.shop_id,
        "report_date": r.report_date.isoformat(),
        "base_currency": r.base_currency,
        "metrics": r.metrics_json,
        "anomalies": r.anomalies_json,
        "inventory_alerts": r.inventory_alerts_json,
        "ai_summary_markdown": r.ai_summary_markdown,
        "delivery_channels": r.delivery_channels,
        "consistency": r.consistency_json,
        "webhook_url": r.webhook_url,
        "dispatch_attempts": r.dispatch_attempts,
        "next_retry_at": r.next_retry_at.isoformat() if r.next_retry_at else None,
        "last_dispatch_error": r.last_dispatch_error,
        "data_origin": r.data_origin,
        "workflow_run_id": r.workflow_run_id,
        "created_at": r.created_at.isoformat(),
    }


@router.get("")
def list_reports(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(DailyReport)
        .where(DailyReport.tenant_id == user.tenant_id)
        .order_by(DailyReport.created_at.desc())
        .limit(30)
    ).all()
    return [_serialize(r) for r in rows]


@router.post("/dispatch/process-due")
def process_due_dispatches(
    limit: int = 50,
    user: CurrentUser = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
):
    """Manually drain due webhook re-dispatches (the scheduler also runs this)."""
    rows = db.scalars(
        select(DailyReport).where(
            DailyReport.tenant_id == user.tenant_id,
            DailyReport.next_retry_at.is_not(None),
        )
    ).all()
    if not rows:
        return {"due": 0, "delivered": 0, "still_failed": 0, "abandoned": 0}
    return process_due_report_dispatches(
        db, tenant_id=user.tenant_id, limit=min(limit, 200), actor_id=user.user_id
    )


@router.post("/generate")
async def generate_report(
    body: GenerateReportRequest,
    user: CurrentUser = Depends(require_roles("admin", "reviewer", "operator")),
    db: Session = Depends(get_db),
):
    shop_id = body.shop_id or (user.shop_ids[0] if user.shop_ids else "")
    if not shop_id:
        shop = db.scalar(select(Shop).where(Shop.tenant_id == user.tenant_id))
        shop_id = shop.id if shop else ""

    # The webhook URL is operator-supplied and we POST to it from inside our network:
    # validate before the workflow runs so a bad URL fails fast with a clear message.
    if body.webhook_url.strip():
        ok, reason = validate_report_webhook(body.webhook_url.strip())
        if not ok:
            raise HTTPException(status_code=400, detail=f"webhook 地址被拒绝：{reason}")

    run = await run_daily_report_workflow(
        db,
        tenant_id=user.tenant_id,
        shop_id=shop_id,
        report_date_str=body.report_date,
        base_currency=body.base_currency,
        actor_id=user.user_id,
        trigger_source="manual",
        webhook_url=body.webhook_url.strip(),
    )
    return {"workflow_run_id": run.id, "status": run.status, "output": run.output_payload}


@router.get("/{report_id}")
def get_report(
    report_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    r = db.scalar(
        select(DailyReport).where(DailyReport.id == report_id, DailyReport.tenant_id == user.tenant_id)
    )
    if r is None:
        raise HTTPException(status_code=404, detail="Report not found")
    return _serialize(r)


@router.post("/{report_id}/dispatch")
def dispatch_report(
    report_id: str,
    user: CurrentUser = Depends(require_roles("admin", "reviewer", "operator")),
    db: Session = Depends(get_db),
):
    """Re-send an existing report to its webhook. Honest result, never a simulated success."""
    r = db.scalar(
        select(DailyReport).where(DailyReport.id == report_id, DailyReport.tenant_id == user.tenant_id)
    )
    if r is None:
        raise HTTPException(status_code=404, detail="Report not found")
    if not r.webhook_url:
        raise HTTPException(
            status_code=400,
            detail="该日报未配置 webhook，只能在站内查看；请重新生成并填写 webhook 地址",
        )
    return redispatch_report(db, report=r, actor_id=user.user_id)


@router.get("/{report_id}/download")
def download_report_markdown(
    report_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    r = db.scalar(select(DailyReport).where(DailyReport.id == report_id, DailyReport.tenant_id == user.tenant_id))
    if r is None:
        raise HTTPException(status_code=404, detail="Report not found")
    return PlainTextResponse(
        content=r.ai_summary_markdown,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="daily-report-{r.report_date}.md"'},
    )
