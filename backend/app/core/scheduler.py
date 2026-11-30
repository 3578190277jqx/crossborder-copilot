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
        return {
            "job_id": "daily_operation_report_job",
            "cron_expression": self.cron_expr,
            "enabled": self.enabled,
            "next_run_time": job.next_run_time.isoformat() if job and job.next_run_time else None,
        }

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
