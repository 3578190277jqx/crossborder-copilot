"""Skills Registry management, enable/disable, standalone execution, and test runner endpoints."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user, require_roles
from app.models.skill import SkillExecutionLog
from app.skills.executor import skill_executor
from app.skills.registry import skills_registry

router = APIRouter(prefix="/skills", tags=["skills"])


class ToggleSkillRequest(BaseModel):
    is_enabled: bool


class ExecuteSkillRequest(BaseModel):
    input: dict[str, Any]


@router.get("")
def list_skills(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    skills_registry.sync_to_db(db)
    skills = skills_registry.list_skills(db)
    return [
        {
            "skill_id": s.skill_id,
            "name": s.manifest["name"],
            "version": s.manifest["version"],
            "category": s.manifest["category"],
            "description": s.manifest["description"],
            "execution_mode": s.manifest["execution_mode"],
            "permission_level": s.manifest["permission_level"],
            "risk_level": s.manifest["risk_level"],
            "requires_human_approval": s.manifest.get("requires_human_approval", False),
            "allowed_agents": s.manifest.get("allowed_agents", []),
            "is_enabled": s.is_enabled,
            "input_schema": s.input_schema,
            "output_schema": s.output_schema,
            "skill_md": s.skill_md,
            "test_case_count": len(s.test_cases),
        }
        for s in skills
    ]


@router.patch("/{skill_id}/toggle")
def toggle_skill(
    skill_id: str,
    body: ToggleSkillRequest,
    user: CurrentUser = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
):
    try:
        rec = skills_registry.set_enabled(db, skill_id, body.is_enabled)
        return {"skill_id": rec.skill_id, "is_enabled": rec.is_enabled}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{skill_id}/execute")
async def execute_skill(
    skill_id: str,
    body: ExecuteSkillRequest,
    user: CurrentUser = Depends(require_roles("admin", "reviewer", "operator")),
    db: Session = Depends(get_db),
):
    try:
        out = await skill_executor.execute(
            db=db,
            tenant_id=user.tenant_id,
            skill_id=skill_id,
            input_payload=body.input,
            agent_name="orchestrator",
            actor_id=user.user_id,
            actor_permission="admin" if user.role == "admin" else "write",
            shop_id=user.shop_ids[0] if user.shop_ids else None,
        )
        return {"skill_id": skill_id, "status": "success", "output": out}
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{skill_id}/test")
async def test_skill(
    skill_id: str,
    include_live_llm: bool = False,
    user: CurrentUser = Depends(require_roles("admin", "reviewer", "operator")),
    db: Session = Depends(get_db),
):
    skill = skills_registry.get_skill(db, skill_id)
    if skill is None:
        raise HTTPException(status_code=404, detail="Skill not found")
    results = []
    for case in skill.test_cases:
        if case.get("mode") == "live_llm" and not include_live_llm:
            results.append(
                {
                    "name": case["name"],
                    "status": "skipped",
                    "reason": "Live LLM test skipped unless include_live_llm=true",
                }
            )
            continue
        try:
            # For hybrid skills in deterministic_only test mode, run script directly
            if case.get("mode") == "deterministic_only" and skill.manifest["execution_mode"] == "hybrid":
                out = await skill_executor._run_deterministic(
                    skill,
                    case["input"],
                    {
                        "db": db,
                        "tenant_id": user.tenant_id,
                        "shop_id": user.shop_ids[0] if user.shop_ids else None,
                        "skill_dir": skill.directory,
                    },
                )
            else:
                out = await skill_executor.execute(
                    db=db,
                    tenant_id=user.tenant_id,
                    skill_id=skill_id,
                    input_payload=case["input"],
                    agent_name="orchestrator",
                    actor_id=user.user_id,
                    actor_permission="admin" if user.role == "admin" else "write",
                    shop_id=user.shop_ids[0] if user.shop_ids else None,
                )
            missing = [k for k in case.get("expected_keys", []) if k not in out]
            results.append(
                {
                    "name": case["name"],
                    "status": "passed" if not missing else "failed",
                    "missing_keys": missing,
                    "output": out,
                }
            )
        except Exception as exc:
            results.append({"name": case["name"], "status": "failed", "error": str(exc)})
    return {"skill_id": skill_id, "results": results}


@router.get("/logs")
def get_skill_logs(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(SkillExecutionLog)
        .where(SkillExecutionLog.tenant_id == user.tenant_id)
        .order_by(SkillExecutionLog.created_at.desc())
        .limit(100)
    ).all()
    return [
        {
            "id": r.id,
            "skill_id": r.skill_id,
            "skill_version": r.skill_version,
            "agent_name": r.agent_name,
            "status": r.status,
            "duration_ms": r.duration_ms,
            "error_message": r.error_message,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]
