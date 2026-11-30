"""Daily report generation, persistence, and explicit channel dispatch audit service."""

from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.models.commerce import DailyReport
from app.services.commerce_service import check_inventory_alerts, detect_order_anomalies
from app.services.finance_service import compute_daily_metrics


def build_deterministic_report_bundle(
    db: Session,
    *,
    tenant_id: str,
    shop_id: str,
    target_date: date | None = None,
    base_currency: str = "USD",
) -> dict[str, Any]:
    rep_date = target_date or datetime.now(UTC).date()
    metrics = compute_daily_metrics(
        db=db,
        tenant_id=tenant_id,
        shop_id=shop_id,
        target_date=rep_date,
        base_currency=base_currency,
    )
    inv_alerts = check_inventory_alerts(db=db, tenant_id=tenant_id, shop_id=shop_id)
    order_anoms = detect_order_anomalies(db=db, tenant_id=tenant_id, shop_id=shop_id)
    return {
        "report_date": rep_date.isoformat(),
        "base_currency": base_currency,
        "metrics": metrics,
        "inventory_alerts": inv_alerts["alerts"],
        "order_anomalies": order_anoms["anomalies"],
    }


def save_daily_report(
    db: Session,
    *,
    tenant_id: str,
    shop_id: str,
    report_date_str: str,
    base_currency: str,
    metrics: dict[str, Any],
    anomalies: list[dict[str, Any]],
    inventory_alerts: list[dict[str, Any]],
    ai_summary_markdown: str,
    workflow_run_id: str | None = None,
    webhook_url: str = "",
) -> DailyReport:
    rep_date = date.fromisoformat(report_date_str)
    data_origins = metrics.get("data_origins", ["simulated"])
    data_origin = "simulated" if "simulated" in data_origins or data_origins == ["none"] else data_origins[0]

    # Never pretend an external webhook succeeded if none is configured
    channels = [
        {
            "channel": "in_app_report_center",
            "status": "delivered",
            "timestamp": datetime.now(UTC).isoformat(),
        }
    ]
    if not webhook_url:
        channels.append(
            {
                "channel": "external_webhook",
                "status": "not_configured",
                "note": "No DingTalk/Feishu/Slack webhook configured; stored in-app only.",
            }
        )

    rec = DailyReport(
        tenant_id=tenant_id,
        shop_id=shop_id,
        report_date=rep_date,
        base_currency=base_currency,
        metrics_json=metrics,
        anomalies_json=anomalies,
        inventory_alerts_json=inventory_alerts,
        ai_summary_markdown=ai_summary_markdown,
        delivery_channels=channels,
        data_origin=data_origin,
        workflow_run_id=workflow_run_id,
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    return rec
