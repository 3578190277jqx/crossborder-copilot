"""Deterministic product import validation, rule-based compliance check, and export generation."""

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.csv_adapter import CSVExcelAdapter
from app.core.config import get_settings
from app.models.product import ListingExport, ProductDraft, ProductLocalization

PROHIBITED_CLAIMS: list[tuple[str, re.Pattern[str], str]] = [
    ("medical_claim", re.compile(r"\b(cure|treat|prevent|heal)\s+(disease|cancer|covid|diabetes)\b|治疗|根治|药效", re.I), "Prohibited medical/therapeutic claim"),
    ("unverified_cert", re.compile(r"\b(FDA\s+approved|CE\s+certified\s+100%|UL\s+approved)\b", re.I), "Requires verifiable regulatory certificate upload before publishing"),
    ("exaggerated_claim", re.compile(r"\b(100%\s+guaranteed|miracle|best\s+in\s+world|#1\s+guaranteed)\b|绝对第一|包治", re.I), "Exaggerated marketing claim restricted on Amazon/TikTok/eBay"),
    ("lithium_battery_hazmat", re.compile(r"\b(lithium|li-ion|lifepo4|18650|battery\s+pack)\b|锂电池", re.I), "Dangerous-goods/battery shipping declaration & UN38.3 required"),
]


def validate_product_record(raw: dict[str, Any]) -> tuple[bool, list[str], dict[str, Any]]:
    errors: list[str] = []
    sku = str(raw.get("sku") or raw.get("SKU") or "").strip()
    title = str(raw.get("source_title") or raw.get("title") or "").strip()
    desc = str(raw.get("source_description") or raw.get("description") or "").strip()
    category = str(raw.get("category") or "General").strip()
    currency = str(raw.get("currency") or "USD").strip().upper()
    target_platform = str(raw.get("target_platform") or "shopify").strip().lower()

    try:
        base_price = float(raw.get("base_price") or raw.get("price") or 0)
    except (TypeError, ValueError):
        base_price = -1.0

    try:
        cost_amount = float(raw.get("cost_amount") or raw.get("cost") or 0)
    except (TypeError, ValueError):
        cost_amount = -1.0

    try:
        weight_kg = float(raw.get("weight_kg") or 0.5)
    except (TypeError, ValueError):
        weight_kg = 0.5

    try:
        stock_qty = int(raw.get("stock_qty") or raw.get("stock") or 50)
    except (TypeError, ValueError):
        stock_qty = 0

    if not sku:
        errors.append("Missing required SKU")
    if not title:
        errors.append("Missing required source_title")
    if base_price <= 0:
        errors.append("base_price must be greater than 0")
    if cost_amount < 0:
        errors.append("cost_amount cannot be negative")

    langs = raw.get("target_languages")
    if isinstance(langs, str):
        target_languages = [x.strip().lower() for x in langs.split(",") if x.strip()]
    elif isinstance(langs, list):
        target_languages = [str(x).strip().lower() for x in langs if str(x).strip()]
    else:
        target_languages = ["en", "de", "ja"]

    attrs = dict(raw.get("attributes")) if isinstance(raw.get("attributes"), dict) else {}
    if isinstance(raw.get("images"), list) and "images" not in attrs:
        attrs["images"] = [str(x).strip() for x in raw["images"] if str(x).strip()]
    if isinstance(raw.get("variants"), list) and "variants" not in attrs:
        attrs["variants"] = raw["variants"]

    normalized = {
        "sku": sku,
        "source_title": title,
        "source_description": desc,
        "category": category,
        "brand": str(raw.get("brand") or "").strip(),
        "cost_amount": round(max(0.0, cost_amount), 2),
        "base_price": round(base_price, 2),
        "currency": currency,
        "weight_kg": round(max(0.01, weight_kg), 3),
        "stock_qty": max(0, stock_qty),
        "target_platform": target_platform,
        "target_languages": target_languages or ["en"],
        "attributes_json": attrs,
    }
    return len(errors) == 0, errors, normalized


def run_deterministic_compliance_rules(text_blob: str, target_platform: str = "shopify") -> dict[str, Any]:
    issues: list[dict[str, str]] = []
    for code, pat, msg in PROHIBITED_CLAIMS:
        m = pat.search(text_blob or "")
        if m:
            severity = "blocked" if code == "medical_claim" else "warning"
            issues.append(
                {
                    "rule": code,
                    "severity": severity,
                    "matched_text": m.group(0),
                    "message": msg,
                    "platform": target_platform,
                }
            )
    has_blocker = any(i["severity"] == "blocked" for i in issues)
    status = "blocked" if has_blocker else ("warning" if issues else "pass")
    return {"compliance_status": status, "rule_issues": issues}


def export_approved_product(
    db: Session,
    *,
    tenant_id: str,
    product_id: str,
    export_format: str,
    actor_id: str,
    channel: str = "csv_file",
) -> ListingExport:
    product = db.scalar(
        select(ProductDraft).where(ProductDraft.id == product_id, ProductDraft.tenant_id == tenant_id)
    )
    if product is None:
        raise ValueError("Product not found")
    if product.status not in ("approved", "exported"):
        raise PermissionError(
            f"Product '{product.sku}' status is '{product.status}'. Human approval is required before export."
        )

    locs = db.scalars(
        select(ProductLocalization).where(
            ProductLocalization.product_id == product.id,
            ProductLocalization.tenant_id == tenant_id,
        )
    ).all()

    payload = {
        "sku": product.sku,
        "source_title": product.source_title,
        "category": product.category,
        "base_price": product.base_price,
        "currency": product.currency,
        "target_platform": product.target_platform,
        "compliance_status": product.compliance_status,
        "compliance_issues": product.compliance_issues,
        "status": product.status,
        "data_origin": product.data_origin,
        "localizations": [
            {
                "language": l.language,
                "generated_title": l.generated_title,
                "bullet_points": l.bullet_points,
                "generated_description": l.generated_description,
                "seo_keywords": l.seo_keywords,
            }
            for l in locs
        ],
    }

    out_path = CSVExcelAdapter.write_listing_export(
        get_settings().resolved_exports_dir / tenant_id,
        product.sku,
        product.target_platform,
        export_format,
        payload,
    )
    product.status = "exported"
    export_rec = ListingExport(
        tenant_id=tenant_id,
        product_id=product.id,
        channel=channel,
        export_format=export_format,
        target_platform=product.target_platform,
        file_path=str(out_path),
        delivery_status="exported_file_only",
        attempts=1,
        created_by=actor_id,
    )
    db.add(export_rec)
    db.commit()
    db.refresh(export_rec)
    return export_rec
