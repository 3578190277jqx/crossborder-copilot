"""Product import, listing workflow trigger, localization preview, and approved export endpoints."""

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.csv_adapter import CSVExcelAdapter
from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user, require_roles
from app.models.product import ListingExport, ProductDraft, ProductLocalization
from app.models.tenant import Shop
from app.services.integration_probe import probe_all, probe_channel
from app.services.listing_publish_service import channel_status, list_exports, publish_listing
from app.services.product_service import export_approved_product, validate_product_record
from app.workflows.listing_workflow import run_product_listing_workflow

router = APIRouter(prefix="/products", tags=["products"])


class ImportProductItem(BaseModel):
    sku: str
    source_title: str
    source_description: str = ""
    category: str = "General"
    brand: str = ""
    cost_amount: float = 0.0
    base_price: float
    currency: str = "USD"
    weight_kg: float = 0.5
    stock_qty: int = 50
    target_platform: str = "shopify"
    target_languages: list[str] = ["en", "de", "ja"]
    attributes: dict[str, Any] = {}
    images: list[str] | None = None
    variants: list[dict[str, Any]] | None = None


class ImportProductsRequest(BaseModel):
    shop_id: str | None = None
    items: list[ImportProductItem]
    data_origin: str = "manual_import"


class ExportRequest(BaseModel):
    export_format: str = "csv"


class PublishRequest(BaseModel):
    channel: str = "csv_file"
    dry_run: bool = False
    force: bool = False


@router.get("/publish/channels")
def get_publish_channels(user: CurrentUser = Depends(get_current_user)):
    """Which publish channels have credentials right now (missing ones are stated, not hidden)."""
    return channel_status()


@router.get("/publish/channels/health")
def get_channels_health(
    user: CurrentUser = Depends(require_roles("admin", "operator")),
    timeout: float = 0.0,
):
    """Probe every channel with one read-only GET. Unconfigured channels are never contacted."""
    return probe_all(timeout=timeout or None)


@router.post("/publish/channels/{channel}/test")
def test_publish_channel(
    channel: str,
    user: CurrentUser = Depends(require_roles("admin", "operator")),
):
    """Verify one channel's credentials against the real platform endpoint."""
    return probe_channel(channel)


@router.get("")
def list_products(
    status: str | None = None,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    stmt = select(ProductDraft).where(ProductDraft.tenant_id == user.tenant_id)
    if status:
        stmt = stmt.where(ProductDraft.status == status)
    rows = db.scalars(stmt.order_by(ProductDraft.updated_at.desc())).all()
    out = []
    for p in rows:
        loc_langs = db.scalars(
            select(ProductLocalization.language).where(ProductLocalization.product_id == p.id)
        ).all()
        out.append(
            {
                "id": p.id,
                "shop_id": p.shop_id,
                "sku": p.sku,
                "source_title": p.source_title,
                "category": p.category,
                "brand": p.brand,
                "cost_amount": p.cost_amount,
                "base_price": p.base_price,
                "currency": p.currency,
                "stock_qty": p.stock_qty,
                "safety_stock": p.safety_stock,
                "target_platform": p.target_platform,
                "target_languages": p.target_languages,
                "generated_languages": list(loc_langs),
                "status": p.status,
                "compliance_status": p.compliance_status,
                "compliance_issues": p.compliance_issues,
                "data_origin": p.data_origin,
                "latest_workflow_run_id": p.latest_workflow_run_id,
                "updated_at": p.updated_at.isoformat(),
            }
        )
    return out


@router.get("/{product_id}")
def get_product_detail(product_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    p = db.scalar(select(ProductDraft).where(ProductDraft.id == product_id, ProductDraft.tenant_id == user.tenant_id))
    if p is None:
        raise HTTPException(status_code=404, detail="Product not found")
    locs = db.scalars(
        select(ProductLocalization).where(ProductLocalization.product_id == p.id)
    ).all()
    exports = db.scalars(
        select(ListingExport).where(ListingExport.product_id == p.id).order_by(ListingExport.created_at.desc())
    ).all()
    return {
        "id": p.id,
        "sku": p.sku,
        "source_title": p.source_title,
        "source_description": p.source_description,
        "category": p.category,
        "brand": p.brand,
        "cost_amount": p.cost_amount,
        "base_price": p.base_price,
        "currency": p.currency,
        "weight_kg": p.weight_kg,
        "stock_qty": p.stock_qty,
        "safety_stock": p.safety_stock,
        "target_platform": p.target_platform,
        "target_languages": p.target_languages,
        "status": p.status,
        "compliance_status": p.compliance_status,
        "compliance_issues": p.compliance_issues,
        "attributes": p.attributes_json or {},
        "data_origin": p.data_origin,
        "updated_at": p.updated_at.isoformat(),
        "localizations": [
            {
                "id": l.id,
                "language": l.language,
                "generated_title": l.generated_title,
                "bullet_points": l.bullet_points,
                "generated_description": l.generated_description,
                "seo_keywords": l.seo_keywords,
                "localization_notes": l.localization_notes,
            }
            for l in locs
        ],
        "exports": [
            {
                "id": e.id,
                "export_format": e.export_format,
                "target_platform": e.target_platform,
                "delivery_status": e.delivery_status,
                "created_at": e.created_at.isoformat(),
            }
            for e in exports
        ],
    }


@router.post("/import")
def import_products_json(
    body: ImportProductsRequest,
    user: CurrentUser = Depends(require_roles("admin", "reviewer", "operator")),
    db: Session = Depends(get_db),
):
    shop_id = body.shop_id or (user.shop_ids[0] if user.shop_ids else None)
    if not shop_id:
        shop = db.scalar(select(Shop).where(Shop.tenant_id == user.tenant_id))
        shop_id = shop.id if shop else ""

    created: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for item in body.items:
        ok, errs, norm = validate_product_record(item.model_dump())
        if not ok:
            rejected.append({"sku": item.sku, "errors": errs})
            continue
        p = ProductDraft(
            tenant_id=user.tenant_id,
            shop_id=shop_id,
            sku=norm["sku"],
            source_title=norm["source_title"],
            source_description=norm["source_description"],
            category=norm["category"],
            brand=norm["brand"],
            cost_amount=norm["cost_amount"],
            base_price=norm["base_price"],
            currency=norm["currency"],
            weight_kg=norm["weight_kg"],
            stock_qty=norm["stock_qty"],
            attributes_json=norm["attributes_json"],
            target_platform=norm["target_platform"],
            target_languages=norm["target_languages"],
            status="imported",
            data_origin=body.data_origin,
        )
        db.add(p)
        db.flush()
        created.append({"id": p.id, "sku": p.sku})
    db.commit()
    return {"imported_count": len(created), "rejected_count": len(rejected), "created": created, "rejected": rejected}


@router.post("/import-file")
async def import_products_file(
    file: UploadFile = File(...),
    shop_id: str = Form(""),
    user: CurrentUser = Depends(require_roles("admin", "reviewer", "operator")),
    db: Session = Depends(get_db),
):
    raw_bytes = await file.read()
    rows = CSVExcelAdapter.parse_products_bytes(raw_bytes, file.filename or "upload.csv")
    resolved_shop = shop_id or (user.shop_ids[0] if user.shop_ids else "")
    if not resolved_shop:
        shop = db.scalar(select(Shop).where(Shop.tenant_id == user.tenant_id))
        resolved_shop = shop.id if shop else ""

    created = []
    rejected = []
    for raw in rows:
        ok, errs, norm = validate_product_record(raw)
        if not ok:
            rejected.append({"row": raw, "errors": errs})
            continue
        p = ProductDraft(
            tenant_id=user.tenant_id,
            shop_id=resolved_shop,
            sku=norm["sku"],
            source_title=norm["source_title"],
            source_description=norm["source_description"],
            category=norm["category"],
            brand=norm["brand"],
            cost_amount=norm["cost_amount"],
            base_price=norm["base_price"],
            currency=norm["currency"],
            weight_kg=norm["weight_kg"],
            stock_qty=norm["stock_qty"],
            attributes_json=norm["attributes_json"],
            target_platform=norm["target_platform"],
            target_languages=norm["target_languages"],
            status="imported",
            data_origin="csv_import",
        )
        db.add(p)
        db.flush()
        created.append({"id": p.id, "sku": p.sku})
    db.commit()
    return {"imported_count": len(created), "rejected_count": len(rejected), "created": created, "rejected": rejected}


@router.post("/{product_id}/listing-workflow")
async def start_listing_workflow(
    product_id: str,
    user: CurrentUser = Depends(require_roles("admin", "reviewer", "operator")),
    db: Session = Depends(get_db),
):
    try:
        run = await run_product_listing_workflow(
            db,
            tenant_id=user.tenant_id,
            product_id=product_id,
            actor_id=user.user_id,
            trigger_source="manual",
        )
        return {"workflow_run_id": run.id, "status": run.status, "output": run.output_payload}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{product_id}/export")
def export_product(
    product_id: str,
    body: ExportRequest,
    user: CurrentUser = Depends(require_roles("admin", "reviewer", "operator")),
    db: Session = Depends(get_db),
):
    try:
        exp = export_approved_product(
            db,
            tenant_id=user.tenant_id,
            product_id=product_id,
            export_format=body.export_format,
            actor_id=user.user_id,
        )
        return {
            "export_id": exp.id,
            "export_format": exp.export_format,
            "delivery_status": exp.delivery_status,
            "download_url": f"/api/v1/products/exports/{exp.id}/download",
        }
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{product_id}/publish")
def publish_product(
    product_id: str,
    body: PublishRequest,
    user: CurrentUser = Depends(require_roles("admin", "reviewer", "operator")),
    db: Session = Depends(get_db),
):
    """Push an approved listing to a real channel, or record precisely why it could not."""
    try:
        return publish_listing(
            db,
            tenant_id=user.tenant_id,
            product_id=product_id,
            channel=body.channel,
            actor_id=user.user_id,
            dry_run=body.dry_run,
            force=body.force,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{product_id}/exports")
def get_product_exports(
    product_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return list_exports(db, tenant_id=user.tenant_id, product_id=product_id)


@router.get("/exports/{export_id}/download")
def download_export(export_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    exp = db.scalar(select(ListingExport).where(ListingExport.id == export_id, ListingExport.tenant_id == user.tenant_id))
    if exp is None or not Path(exp.file_path).exists():
        raise HTTPException(status_code=404, detail="Export file not found")
    return FileResponse(exp.file_path, filename=Path(exp.file_path).name)
