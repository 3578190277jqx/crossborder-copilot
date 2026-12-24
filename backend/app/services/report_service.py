"""Daily report generation, persistence, and explicit channel dispatch audit service."""

from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.commerce import DailyReport
from app.services.commerce_service import check_inventory_alerts, detect_order_anomalies
from app.services.finance_service import compute_daily_metrics
from app.services.webhook_service import post_webhook, validate_webhook_url

IN_APP_CHANNEL = "in_app_report_center"
WEBHOOK_CHANNEL = "external_webhook"

DELIVERED = "delivered"
NOT_CONFIGURED = "not_configured"
BLOCKED = "blocked"
FAILED = "failed"
ABANDONED = "abandoned"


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


def _backoff_seconds(attempts: int) -> int:
    settings = get_settings()
    raw = settings.report_dispatch_retry_base_seconds * (2 ** max(0, attempts - 1))
    return int(min(raw, settings.report_dispatch_retry_max_seconds))


def _webhook_payload(report: DailyReport) -> dict[str, Any]:
    return {
        "report_date": report.report_date.isoformat(),
        "base_currency": report.base_currency,
        "data_origin": report.data_origin,
        "metrics": report.metrics_json,
        "anomalies": report.anomalies_json,
        "inventory_alerts": report.inventory_alerts_json,
        "consistency": report.consistency_json,
        "markdown": report.ai_summary_markdown,
    }


def _dispatch_webhook(report: DailyReport) -> dict[str, Any]:
    """Send the report payload and return an honest channel audit entry."""
    now = datetime.now(UTC).isoformat()
    if not report.webhook_url:
        return {
            "channel": WEBHOOK_CHANNEL,
            "status": NOT_CONFIGURED,
            "timestamp": now,
            "note": "No DingTalk/Feishu/Slack webhook configured; stored in-app only.",
        }

    result = post_webhook(
        report.webhook_url,
        _webhook_payload(report),
        timeout=8.0,
    )
    if result["ok"]:
        return {
            "channel": WEBHOOK_CHANNEL,
            "status": DELIVERED,
            "timestamp": now,
            "http_status": result["http_status"],
        }
    status = BLOCKED if result["status"] == "blocked" else FAILED
    return {
        "channel": WEBHOOK_CHANNEL,
        "status": status,
        "timestamp": now,
        "http_status": result["http_status"],
        "note": result["error"],
    }


def _apply_dispatch_outcome(report: DailyReport, entry: dict[str, Any]) -> dict[str, Any]:
    """Update retry state from a channel entry; returns the entry with its final status.

    A blocked URL or an unconfigured webhook is never queued for retry - retrying cannot
    change the outcome, it would only produce noise in the queue.
    """
    settings = get_settings()
    if entry["status"] == DELIVERED:
        report.next_retry_at = None
        report.last_dispatch_error = ""
        return entry

    report.last_dispatch_error = (entry.get("note") or entry["status"])[:500]
    if entry["status"] in (NOT_CONFIGURED, BLOCKED):
        report.next_retry_at = None
        return entry

    report.dispatch_attempts = (report.dispatch_attempts or 0) + 1
    if report.dispatch_attempts >= settings.report_dispatch_max_attempts:
        report.next_retry_at = None
        return {
            **entry,
            "status": ABANDONED,
            "note": (entry.get("note") or "") + f" | 已达最大重试次数 {report.dispatch_attempts}",
        }
    delay = _backoff_seconds(report.dispatch_attempts)
    report.next_retry_at = datetime.now(UTC) + timedelta(seconds=delay)
    return entry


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
    consistency: dict[str, Any] | None = None,
    workflow_run_id: str | None = None,
    webhook_url: str = "",
) -> DailyReport:
    """Insert-or-update one report per (tenant, shop, date).

    Re-running the workflow for the same day must not create a second report: the existing
    row is refreshed in place, so the report centre never shows duplicate days.
    """
    rep_date = date.fromisoformat(report_date_str)
    data_origins = metrics.get("data_origins", ["simulated"])
    data_origin = "simulated" if "simulated" in data_origins or data_origins == ["none"] else data_origins[0]

    rec = db.scalar(
        select(DailyReport).where(
            DailyReport.tenant_id == tenant_id,
            DailyReport.shop_id == shop_id,
            DailyReport.report_date == rep_date,
        )
    )
    is_new = rec is None
    if rec is None:
        rec = DailyReport(
            tenant_id=tenant_id,
            shop_id=shop_id,
            report_date=rep_date,
            base_currency=base_currency,
        )
        db.add(rec)

    rec.base_currency = base_currency
    rec.metrics_json = metrics
    rec.anomalies_json = anomalies
    rec.inventory_alerts_json = inventory_alerts
    rec.ai_summary_markdown = ai_summary_markdown
    rec.consistency_json = consistency or {}
    rec.data_origin = data_origin
    rec.workflow_run_id = workflow_run_id
    rec.webhook_url = webhook_url or ""

    entry = _dispatch_webhook(rec)
    if is_new:
        rec.dispatch_attempts = 0
    entry = _apply_dispatch_outcome(rec, entry)
    rec.delivery_channels = [
        {
            "channel": IN_APP_CHANNEL,
            "status": DELIVERED,
            "timestamp": datetime.now(UTC).isoformat(),
        },
        entry,
    ]

    db.commit()
    db.refresh(rec)
    return rec


def redispatch_report(db: Session, *, report: DailyReport, actor_id: str | None = None) -> dict[str, Any]:
    """Re-send an existing report to its configured webhook (manual retry)."""
    entry = _dispatch_webhook(report)
    entry = _apply_dispatch_outcome(report, entry)
    others = [c for c in (report.delivery_channels or []) if c.get("channel") != WEBHOOK_CHANNEL]
    report.delivery_channels = others + [entry]
    db.commit()
    db.refresh(report)
    return {
        "report_id": report.id,
        "delivery": entry,
        "dispatch_attempts": report.dispatch_attempts,
        "next_retry_at": report.next_retry_at.isoformat() if report.next_retry_at else None,
        "actor_id": actor_id,
    }


def validate_report_webhook(url: str) -> tuple[bool, str]:
    return validate_webhook_url(url, allow_http=get_settings().webhook_allow_http)


def due_report_dispatches(
    db: Session, *, tenant_id: str | None = None, limit: int = 50
) -> list[DailyReport]:
    now = datetime.now(UTC)
    stmt = (
        select(DailyReport)
        .where(
            DailyReport.webhook_url != "",
            DailyReport.next_retry_at.is_not(None),
            DailyReport.next_retry_at <= now,
        )
        .order_by(DailyReport.next_retry_at.asc())
        .limit(limit)
    )
    if tenant_id is not None:
        stmt = stmt.where(DailyReport.tenant_id == tenant_id)
    return list(db.scalars(stmt).all())


def process_due_report_dispatches(
    db: Session,
    *,
    tenant_id: str | None = None,
    limit: int = 50,
    actor_id: str = "scheduler",
) -> dict[str, Any]:
    rows = due_report_dispatches(db, tenant_id=tenant_id, limit=limit)
    stats = {"due": len(rows), "delivered": 0, "still_failed": 0, "abandoned": 0}
    for report in rows:
        result = redispatch_report(db, report=report, actor_id=actor_id)
        status = result["delivery"]["status"]
        if status == DELIVERED:
            stats["delivered"] += 1
        elif status == ABANDONED:
            stats["abandoned"] += 1
        else:
            stats["still_failed"] += 1
    return stats
