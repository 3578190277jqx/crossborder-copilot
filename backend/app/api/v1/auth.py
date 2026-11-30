"""Authentication, tenant context, and RBAC user management endpoints."""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import (
    CurrentUser,
    create_access_token,
    get_current_user,
    hash_password,
    require_roles,
    verify_password,
)
from app.models.observability import AuditLog
from app.models.tenant import Shop, Tenant, User

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class CreateUserRequest(BaseModel):
    email: EmailStr
    full_name: str
    password: str
    role: str = "operator"


@router.post("/login")
def login(body: LoginRequest, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email))
    if not user or not user.is_active or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")

    tenant = db.get(Tenant, user.tenant_id)
    shops = db.scalars(select(Shop).where(Shop.tenant_id == user.tenant_id)).all()
    token = create_access_token(
        {
            "sub": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "role": user.role,
            "tenant_id": user.tenant_id,
            "shop_ids": user.shop_ids,
        }
    )
    db.add(
        AuditLog(
            tenant_id=user.tenant_id,
            actor_id=user.id,
            action="user_login",
            resource_type="user",
            resource_id=user.id,
            details_json={"email": user.email, "role": user.role},
        )
    )
    db.commit()

    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "role": user.role,
            "tenant_id": user.tenant_id,
            "tenant_name": tenant.name if tenant else "",
            "data_mode": tenant.data_mode if tenant else "simulated",
            "base_currency": tenant.base_currency if tenant else "USD",
            "shops": [
                {
                    "id": s.id,
                    "name": s.name,
                    "platform": s.platform,
                    "market_region": s.market_region,
                    "default_currency": s.default_currency,
                    "adapter_status": s.adapter_status,
                }
                for s in shops
            ],
        },
    }


@router.get("/me")
def me(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    tenant = db.get(Tenant, user.tenant_id)
    shops = db.scalars(select(Shop).where(Shop.tenant_id == user.tenant_id)).all()
    return {
        "id": user.user_id,
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
        "tenant_id": user.tenant_id,
        "tenant_name": tenant.name if tenant else "",
        "data_mode": tenant.data_mode if tenant else "simulated",
        "base_currency": tenant.base_currency if tenant else "USD",
        "shops": [
            {
                "id": s.id,
                "name": s.name,
                "platform": s.platform,
                "market_region": s.market_region,
                "default_currency": s.default_currency,
                "adapter_status": s.adapter_status,
            }
            for s in shops
        ],
    }


@router.get("/users")
def list_users(user: CurrentUser = Depends(require_roles("admin", "reviewer")), db: Session = Depends(get_db)):
    rows = db.scalars(select(User).where(User.tenant_id == user.tenant_id)).all()
    return [
        {
            "id": u.id,
            "email": u.email,
            "full_name": u.full_name,
            "role": u.role,
            "is_active": u.is_active,
            "created_at": u.created_at.isoformat(),
        }
        for u in rows
    ]


@router.post("/users")
def create_user(
    body: CreateUserRequest,
    user: CurrentUser = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    if body.role not in ("admin", "reviewer", "operator", "cs_agent", "viewer"):
        raise HTTPException(status_code=400, detail="Invalid role")
    if db.scalar(select(User).where(User.email == body.email)):
        raise HTTPException(status_code=409, detail="Email already exists")
    shops = db.scalars(select(Shop).where(Shop.tenant_id == user.tenant_id)).all()
    new_u = User(
        tenant_id=user.tenant_id,
        email=body.email,
        full_name=body.full_name,
        password_hash=hash_password(body.password),
        role=body.role,
        shop_ids=[s.id for s in shops],
    )
    db.add(new_u)
    db.commit()
    db.refresh(new_u)
    return {"id": new_u.id, "email": new_u.email, "role": new_u.role}
