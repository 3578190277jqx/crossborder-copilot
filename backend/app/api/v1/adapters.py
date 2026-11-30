"""Commerce Adapters status & Benchmark Evaluation endpoints."""

from dataclasses import asdict

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.csv_adapter import CSVExcelAdapter
from app.adapters.mock_provider import MockCommerceProvider
from app.adapters.stubs import get_reserved_adapters
from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user, require_roles
from app.models.observability import EvalRun
from app.services.eval_service import run_benchmark_suite

router = APIRouter(tags=["adapters_and_eval"])


@router.get("/adapters")
def list_adapters(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    adapters = [
        MockCommerceProvider(db).get_status(),
        CSVExcelAdapter().get_status(),
        *[a.get_status() for a in get_reserved_adapters()],
    ]
    return [asdict(a) for a in adapters]


@router.get("/eval/runs")
def list_eval_runs(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(EvalRun).where(EvalRun.tenant_id == user.tenant_id).order_by(EvalRun.created_at.desc()).limit(30)
    ).all()
    return [
        {
            "id": r.id,
            "suite_name": r.suite_name,
            "environment": r.environment,
            "model_used": r.model_used,
            "total_cases": r.total_cases,
            "passed_cases": r.passed_cases,
            "metrics": r.metrics_json,
            "cases": r.cases_json,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


@router.post("/eval/run")
async def trigger_eval_run(
    user: CurrentUser = Depends(require_roles("admin", "reviewer", "operator")),
    db: Session = Depends(get_db),
):
    rec = await run_benchmark_suite(db, tenant_id=user.tenant_id, actor_id=user.user_id)
    return {
        "id": rec.id,
        "suite_name": rec.suite_name,
        "environment": rec.environment,
        "total_cases": rec.total_cases,
        "passed_cases": rec.passed_cases,
        "metrics": rec.metrics_json,
        "cases": rec.cases_json,
    }
