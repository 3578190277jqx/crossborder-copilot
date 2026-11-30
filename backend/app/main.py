"""FastAPI application entrypoint."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import (
    adapters,
    agent,
    approvals,
    auth,
    dashboard,
    knowledge,
    models_config,
    orders,
    products,
    reports,
    skills,
    support,
    traces,
    workflows,
)
from app.core.config import get_settings
from app.core.database import SessionLocal, init_db
from app.core.scheduler import report_scheduler
from app.seed.bootstrap import ensure_seed_data


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    db = SessionLocal()
    try:
        await ensure_seed_data(db)
    finally:
        db.close()
    report_scheduler.start()
    try:
        yield
    finally:
        report_scheduler.shutdown()


settings = get_settings()
app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="Cross-Border E-Commerce AI Agent & Workflow Automation Platform",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

API_PREFIX = "/api/v1"
app.include_router(auth.router, prefix=API_PREFIX)
app.include_router(dashboard.router, prefix=API_PREFIX)
app.include_router(agent.router, prefix=API_PREFIX)
app.include_router(skills.router, prefix=API_PREFIX)
app.include_router(workflows.router, prefix=API_PREFIX)
app.include_router(products.router, prefix=API_PREFIX)
app.include_router(support.router, prefix=API_PREFIX)
app.include_router(knowledge.router, prefix=API_PREFIX)
app.include_router(orders.router, prefix=API_PREFIX)
app.include_router(reports.router, prefix=API_PREFIX)
app.include_router(approvals.router, prefix=API_PREFIX)
app.include_router(traces.router, prefix=API_PREFIX)
app.include_router(models_config.router, prefix=API_PREFIX)
app.include_router(adapters.router, prefix=API_PREFIX)


@app.get("/health")
def health():
    return {"status": "ok", "app": settings.app_name, "env": settings.app_env}
