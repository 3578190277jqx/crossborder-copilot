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
from app.workflows.daily_report_workflow import run_daily_report_workflow

router = APIRouter(prefix="/reports", tags=["reports"])


class GenerateReportRequest(BaseModel):
    shop_id: str | None = None
    report_date: str | None = None
    base_currency: str = "USD"
    webhook_url: str = ""


@router.get("")
def list_reports(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(DailyReport)
        .where(DailyReport.tenant_id == user.tenant_id)
        .order_by(DailyReport.created_at.desc())
        .limit(30)
    ).all()
    return [
        {
            "id": r.id,
            "shop_id": r.shop_id,
            "report_date": r.report_date.isoformat(),
            "base_currency": r.base_currency,
            "metrics": r.metrics_json,
            "anomalies": r.anomalies_json,
            "inventory_alerts": r.inventory_alerts_json,
            "ai_summary_markdown": r.ai_summary_markdown,
            "delivery_channels": r.delivery_channels,
            "data_origin": r.data_origin,
            "workflow_run_id": r.workflow_run_id,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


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
    run = await run_daily_report_workflow(
        db,
        tenant_id=user.tenant_id,
        shop_id=shop_id,
        report_date_str=body.report_date,
        base_currency=body.base_currency,
        actor_id=user.user_id,
        trigger_source="manual",
        webhook_url=body.webhook_url,
    )
    return {"workflow_run_id": run.id, "status": run.status, "output": run.output_payload}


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
