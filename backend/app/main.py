"""FastAPI application entrypoint."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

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
from app.core.security import validate_runtime_security_settings
from app.seed.bootstrap import ensure_seed_data


@asynccontextmanager
async def lifespan(app: FastAPI):
    validate_runtime_security_settings()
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

logger = logging.getLogger("app.errors")


@app.exception_handler(RuntimeError)
async def workflow_runtime_error_handler(request: Request, exc: RuntimeError) -> JSONResponse:
    """Workflow / LLM gateway failures must reach clients as actionable JSON, never a bare 500."""
    logger.warning("workflow runtime error on %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(
        status_code=502,
        content={
            "detail": f"执行失败（外部模型或工作流节点异常）：{exc}",
            "error_type": "runtime_error",
            "path": request.url.path,
        },
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={
            "detail": f"服务端错误：{type(exc).__name__}: {exc}",
            "error_type": "unhandled",
            "path": request.url.path,
        },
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
