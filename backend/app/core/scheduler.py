"""APScheduler background cron manager for scheduled daily operation reports."""

import asyncio
import logging
from typing import Any

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import select

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.models.tenant import Shop, Tenant
from app.services.report_service import process_due_report_dispatches
from app.services.support_delivery_service import process_due_retries
from app.workflows.daily_report_workflow import run_daily_report_workflow

logger = logging.getLogger(__name__)


class ReportSchedulerManager:
    def __init__(self) -> None:
        self.scheduler = AsyncIOScheduler(timezone="UTC")
        self.cron_expr = get_settings().daily_report_cron
        self.enabled = True
        self._started = False

    def start(self) -> None:
        if self._started:
            return
        self._register_job(self.cron_expr)
        # Customer-reply delivery retries: blocked replies are retried with exponential
        # backoff, so a channel coming online drains the queue without human action.
        self.scheduler.add_job(
            self._process_delivery_retries,
            trigger="interval",
            seconds=get_settings().cs_delivery_retry_interval_seconds,
            id="cs_delivery_retry_job",
            replace_existing=True,
        )
        self.scheduler.add_job(
            self._process_report_dispatches,
            trigger="interval",
            seconds=get_settings().cs_delivery_retry_interval_seconds,
            id="report_dispatch_retry_job",
            replace_existing=True,
        )
        self.scheduler.start()
        self._started = True

    def shutdown(self) -> None:
        if self._started:
            self.scheduler.shutdown(wait=False)
            self._started = False

    def _register_job(self, cron_expr: str) -> None:
        parts = cron_expr.strip().split()
        if len(parts) != 5:
            parts = ["0", "8", "*", "*", "*"]
        trigger = CronTrigger(minute=parts[0], hour=parts[1], day=parts[2], month=parts[3], day_of_week=parts[4], timezone="UTC")
        self.scheduler.add_job(
            self._run_scheduled_reports,
            trigger=trigger,
            id="daily_operation_report_job",
            replace_existing=True,
        )

    def update_schedule(self, cron_expr: str, enabled: bool) -> dict[str, Any]:
        parts = cron_expr.strip().split()
        if len(parts) != 5:
            raise ValueError("Cron expression must have 5 fields (e.g. '0 8 * * *')")
        self.cron_expr = cron_expr.strip()
        self.enabled = enabled
        if self._started:
            if enabled:
                self._register_job(self.cron_expr)
                self.scheduler.resume_job("daily_operation_report_job")
            else:
                if self.scheduler.get_job("daily_operation_report_job"):
                    self.scheduler.pause_job("daily_operation_report_job")
        return self.get_status()

    def get_status(self) -> dict[str, Any]:
        job = self.scheduler.get_job("daily_operation_report_job") if self._started else None
        retry_job = self.scheduler.get_job("cs_delivery_retry_job") if self._started else None
        return {
            "job_id": "daily_operation_report_job",
            "cron_expression": self.cron_expr,
            "enabled": self.enabled,
            "next_run_time": job.next_run_time.isoformat() if job and job.next_run_time else None,
            "delivery_retry_job": {
                "job_id": "cs_delivery_retry_job",
                "interval_seconds": get_settings().cs_delivery_retry_interval_seconds,
                "next_run_time": (
                    retry_job.next_run_time.isoformat() if retry_job and retry_job.next_run_time else None
                ),
            },
            "report_dispatch_retry_job": {
                "job_id": "report_dispatch_retry_job",
                "interval_seconds": get_settings().cs_delivery_retry_interval_seconds,
                "next_run_time": (
                    (self.scheduler.get_job("report_dispatch_retry_job").next_run_time.isoformat())
                    if self._started and self.scheduler.get_job("report_dispatch_retry_job")
                    and self.scheduler.get_job("report_dispatch_retry_job").next_run_time
                    else None
                ),
            },
        }

    def _process_report_dispatches(self) -> None:
        """Drain due daily-report webhook re-dispatches."""
        db = SessionLocal()
        try:
            stats = process_due_report_dispatches(db, limit=100)
            if stats["due"]:
                logger.info(
                    "Report dispatch retries: due=%s delivered=%s failed=%s abandoned=%s",
                    stats["due"],
                    stats["delivered"],
                    stats["still_failed"],
                    stats["abandoned"],
                )
        except Exception as exc:  # noqa: BLE001 - a scheduler tick must never kill the loop
            logger.exception("Report dispatch retry tick failed: %s", exc)
        finally:
            db.close()

    def _process_delivery_retries(self) -> None:
        """Drain due customer-reply retries for every tenant."""
        db = SessionLocal()
        try:
            stats = process_due_retries(db, limit=100)
            if stats["due"]:
                logger.info(
                    "CS delivery retries: due=%s sent=%s blocked=%s abandoned=%s",
                    stats["due"],
                    stats["sent"],
                    stats["still_blocked"],
                    stats["abandoned"],
                )
        except Exception as exc:  # noqa: BLE001 - a scheduler tick must never kill the loop
            logger.exception("CS delivery retry tick failed: %s", exc)
        finally:
            db.close()

    async def _run_scheduled_reports(self) -> None:
        if not self.enabled:
            return
        db = SessionLocal()
        try:
            tenants = db.scalars(select(Tenant)).all()
            for t in tenants:
                shop = db.scalar(select(Shop).where(Shop.tenant_id == t.id))
                if not shop:
                    continue
                try:
                    await run_daily_report_workflow(
                        db,
                        tenant_id=t.id,
                        shop_id=shop.id,
                        base_currency=t.base_currency,
                        actor_id="scheduler",
                        trigger_source="cron",
                    )
                except Exception as exc:
                    logger.exception("Scheduled daily report failed for tenant %s: %s", t.id, exc)
        finally:
            db.close()


report_scheduler = ReportSchedulerManager()
