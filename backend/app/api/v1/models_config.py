"""Unified LLM Gateway configuration, encrypted API key storage, connectivity testing, and switching."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import (
    CurrentUser,
    decrypt_secret,
    encrypt_secret,
    get_current_user,
    mask_secret,
    require_roles,
    validate_model_base_url,
)
from app.llm.gateway import llm_gateway
from app.models.observability import AuditLog
from app.models.tenant import ModelProviderConfig

router = APIRouter(prefix="/models", tags=["models"])


class UpsertModelConfigRequest(BaseModel):
    provider: str
    display_name: str
    model_name: str
    embedding_model: str = ""
    base_url: str = ""
    api_key: str = ""


class ActivateModelRequest(BaseModel):
    config_id: str
    mode: str = "chat"  # chat | embedding | both


@router.get("")
def list_model_configs(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(ModelProviderConfig).where(ModelProviderConfig.tenant_id == user.tenant_id)
    ).all()
    return [
        {
            "id": c.id,
            "provider": c.provider,
            "display_name": c.display_name,
            "model_name": c.model_name,
            "embedding_model": c.embedding_model,
            "base_url": c.base_url,
            "has_api_key": bool(c.encrypted_api_key),
            "api_key_masked": mask_secret(decrypt_secret(c.encrypted_api_key)) if c.encrypted_api_key else "",
            "is_active_chat": c.is_active_chat,
            "is_active_embedding": c.is_active_embedding,
            "last_test_status": c.last_test_status,
            "last_test_message": c.last_test_message,
        }
        for c in rows
    ]


@router.post("/configs")
def upsert_model_config(
    body: UpsertModelConfigRequest,
    user: CurrentUser = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    ok_url, url_reason = validate_model_base_url(body.provider, body.base_url)
    if not ok_url:
        raise HTTPException(status_code=400, detail=url_reason)

    cfg = db.scalar(
        select(ModelProviderConfig).where(
            ModelProviderConfig.tenant_id == user.tenant_id,
            ModelProviderConfig.provider == body.provider,
        )
    )
    if cfg is None:
        cfg = ModelProviderConfig(
            tenant_id=user.tenant_id,
            provider=body.provider,
            display_name=body.display_name,
            model_name=body.model_name,
            embedding_model=body.embedding_model,
            base_url=body.base_url,
            encrypted_api_key=encrypt_secret(body.api_key) if body.api_key else "",
        )
        db.add(cfg)
    else:
        cfg.display_name = body.display_name
        cfg.model_name = body.model_name
        cfg.embedding_model = body.embedding_model
        cfg.base_url = body.base_url
        if body.api_key:
            cfg.encrypted_api_key = encrypt_secret(body.api_key)

    db.add(
        AuditLog(
            tenant_id=user.tenant_id,
            actor_id=user.user_id,
            action="model_config_updated",
            resource_type="model_provider_config",
            resource_id=body.provider,
            details_json={"model": body.model_name, "api_key_updated": bool(body.api_key)},
        )
    )
    db.commit()
    db.refresh(cfg)
    return {"id": cfg.id, "provider": cfg.provider, "model_name": cfg.model_name}


@router.post("/configs/{config_id}/test")
async def test_model_config(
    config_id: str,
    user: CurrentUser = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
):
    cfg = db.scalar(
        select(ModelProviderConfig).where(
            ModelProviderConfig.id == config_id,
            ModelProviderConfig.tenant_id == user.tenant_id,
        )
    )
    if cfg is None:
        raise HTTPException(status_code=404, detail="Model config not found")
    res = await llm_gateway.test_connection(
        provider=cfg.provider,
        model=cfg.model_name,
        base_url=cfg.base_url,
        api_key=decrypt_secret(cfg.encrypted_api_key),
        embedding_model=cfg.embedding_model,
    )
    cfg.last_test_status = "connected" if res.get("ok") else "failed"
    cfg.last_test_message = res.get("sample_reply") or res.get("error", "")
    db.commit()
    return res


@router.put("/active")
def activate_model_config(
    body: ActivateModelRequest,
    user: CurrentUser = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    target = db.scalar(
        select(ModelProviderConfig).where(
            ModelProviderConfig.id == body.config_id,
            ModelProviderConfig.tenant_id == user.tenant_id,
        )
    )
    if target is None:
        raise HTTPException(status_code=404, detail="Model config not found")

    all_cfgs = db.scalars(
        select(ModelProviderConfig).where(ModelProviderConfig.tenant_id == user.tenant_id)
    ).all()
    if body.mode in ("chat", "both"):
        for c in all_cfgs:
            c.is_active_chat = c.id == target.id
    if body.mode in ("embedding", "both"):
        for c in all_cfgs:
            c.is_active_embedding = c.id == target.id
    db.commit()
    return {"id": target.id, "provider": target.provider, "model_name": target.model_name, "mode": body.mode}
