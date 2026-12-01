"""Publish an approved product listing to a real channel, or record why it could not.

The audit trail is the point: every call writes one `ListingExport` row whose
`delivery_status` says exactly what happened. There is no branch that reports success without
a marketplace response.

Status vocabulary (never mix these up):
  exported_file_only  local CSV/JSON artifact written; no external system involved
  not_configured      required credentials are absent - nothing was sent
  rejected            platform validation failed before sending (title too long, price <= 0…)
  delivered           marketplace returned 2xx, its own business state did not reject the
                      submission, and an identifier came back for reconciliation
  failed              transport failed, the platform refused the submission in its business
                      state, or the response carried no identifier to confirm acceptance

HTTP 2xx only means the request was received. Amazon answers
`200 {"sku": ..., "status": "INVALID", "issues": [...]}` when it refuses a listing, so the
identifier alone must never be read as acceptance.
"""

from __future__ import annotations

from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.product import ListingExport, ProductDraft, ProductLocalization
from app.services.listing_mapper import (
    CHANNELS,
    build_publish_request,
    extract_external_id,
    listing_preview,
    required_options,
)
from app.services.product_service import export_approved_product

DELIVERED = "delivered"
NOT_CONFIGURED = "not_configured"
REJECTED = "rejected"
FAILED = "failed"
EXPORTED_FILE_ONLY = "exported_file_only"

_SENSITIVE_HEADERS = {"x-shopify-access-token", "x-amz-access-token", "authorization", "x-tts-access-token"}

# Business states a platform reports inside a 2xx body. Keeping the two sets separate means an
# unknown value falls through to "unknown" instead of being guessed into acceptance.
_REJECTING_STATUS = frozenset({"INVALID", "REJECTED", "FAILED", "ERROR", "DENIED", "CANCELLED"})
_ACCEPTING_STATUS = frozenset({"ACCEPTED", "VALID", "SUCCESS", "OK", "PUBLISHED", "ACTIVE"})

ACCEPTED = "accepted"
REFUSED = "rejected"
UNKNOWN = "unknown"


def _amazon_issue_detail(payload: dict[str, Any]) -> str:
    """Collect the platform's own refusal reasons so the operator sees why it was rejected."""
    issues = payload.get("issues")
    if not isinstance(issues, list):
        return ""
    parts: list[str] = []
    for issue in issues[:5]:
        if not isinstance(issue, dict):
            continue
        code = str(issue.get("code") or "").strip()
        message = str(issue.get("message") or "").strip()
        attribute = str(issue.get("attributeName") or "").strip()
        chunk = " ".join(part for part in (code, message) if part)
        if attribute:
            chunk = f"{chunk} ({attribute})".strip()
        if chunk:
            parts.append(chunk)
    return "; ".join(parts)


def interpret_publish_outcome(channel: str, payload: Any) -> tuple[str, str]:
    """Decide acceptance from the platform's own business state, not from the HTTP code.

    Returns ("accepted" | "rejected" | "unknown", detail). Only channels whose 2xx body
    carries a documented business state are judged here; everything else returns "unknown"
    and keeps the previous identifier-based behaviour.
    """
    if not isinstance(payload, dict):
        return UNKNOWN, ""
    if channel != "amazon_sp_api":
        return UNKNOWN, ""

    raw_status = payload.get("status")
    if raw_status is None:
        return UNKNOWN, "响应未包含业务状态 status"
    status = str(raw_status).strip().upper()
    if not status:
        return UNKNOWN, "响应包含空的业务状态 status"
    if status in _REJECTING_STATUS:
        return REFUSED, _amazon_issue_detail(payload) or f"平台业务状态 {status}"
    if status in _ACCEPTING_STATUS:
        return ACCEPTED, status
    return UNKNOWN, f"未识别的平台业务状态 {status}"


CHANNEL_LABELS: dict[str, str] = {
    "csv_file": "CSV/JSON 导出（本地文件）",
    "shopify": "Shopify Admin API",
    "amazon_sp_api": "Amazon SP-API Listings Items",
    "tiktok_shop": "TikTok Shop API",
    "ebay": "eBay Sell Inventory API",
}


def _options_for(channel: str, product: ProductDraft) -> tuple[dict[str, Any], list[str]]:
    """Collect channel options from settings and report which required ones are missing."""
    s = get_settings()
    table: dict[str, dict[str, Any]] = {
        "shopify": {
            "shop_domain": s.shopify_shop_domain,
            "access_token": s.shopify_access_token,
            "api_version": s.shopify_api_version,
        },
        "amazon_sp_api": {
            "access_token": s.sp_api_access_token,
            "seller_id": s.sp_api_seller_id,
            "marketplace_id": s.sp_api_marketplace_id,
            "endpoint": s.sp_api_endpoint,
            "product_type": s.sp_api_product_type,
        },
        "tiktok_shop": {
            "access_token": s.tiktok_access_token,
            "endpoint": s.tiktok_shop_endpoint,
            "category_id": s.tiktok_category_id,
            "warehouse_id": s.tiktok_warehouse_id,
        },
        "ebay": {
            "access_token": s.ebay_access_token,
            "endpoint": s.ebay_endpoint,
            "content_language": s.ebay_content_language,
        },
    }
    options = table.get(channel, {})
    missing = [key for key in required_options(channel) if not str(options.get(key) or "").strip()]
    return options, missing


def channel_status() -> list[dict[str, Any]]:
    """Which publish channels are usable right now. Absence of credentials is stated, not faked."""
    s = get_settings()
    out: list[dict[str, Any]] = [
        {
            "channel": "csv_file",
            "label": CHANNEL_LABELS["csv_file"],
            "configured": True,
            "missing": [],
            "note": "始终可用：写出 CSV/JSON 文件，状态 exported_file_only",
        }
    ]
    for channel in CHANNELS:
        if channel == "csv_file":
            continue
        options, missing = _options_for(channel, None)  # type: ignore[arg-type]
        out.append(
            {
                "channel": channel,
                "label": CHANNEL_LABELS[channel],
                "configured": not missing,
                "missing": missing,
                "note": (
                    "已配置凭据，执行前仍需验证渠道支持此商品"
                    if not missing
                    else f"NOT_CONFIGURED：缺少 {', '.join(missing)}，绝不会假装上架成功"
                ),
            }
        )
    _ = s
    return out


def _approved_payload(db: Session, product: ProductDraft, tenant_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    locs = db.scalars(
        select(ProductLocalization).where(
            ProductLocalization.product_id == product.id,
            ProductLocalization.tenant_id == tenant_id,
        )
    ).all()
    if not locs:
        raise ValueError("该商品没有任何已生成的本地化内容，无法上架")
    chosen = next((x for x in locs if x.language == "en"), locs[0])
    payload = {
        "sku": product.sku,
        "brand": product.brand,
        "category": product.category,
        "base_price": product.base_price,
        "currency": product.currency,
        "weight_kg": product.weight_kg,
        "stock_qty": product.stock_qty,
        "target_platform": product.target_platform,
        "compliance_status": product.compliance_status,
        "status": product.status,
        "data_origin": product.data_origin,
        "source_title": product.source_title,
        "attributes": product.attributes_json or {},
    }
    loc = {
        "language": chosen.language,
        "generated_title": chosen.generated_title,
        "bullet_points": chosen.bullet_points,
        "generated_description": chosen.generated_description,
        "seo_keywords": chosen.seo_keywords,
    }
    return payload, loc


def _record(
    db: Session,
    *,
    tenant_id: str,
    product: ProductDraft,
    channel: str,
    status: str,
    actor_id: str,
    export_format: str = "api",
    file_path: str = "",
    http_status: int | None = None,
    external_id: str = "",
    error_message: str = "",
    attempts: int = 0,
    request_json: dict[str, Any] | None = None,
    response_excerpt: str = "",
) -> ListingExport:
    rec = ListingExport(
        tenant_id=tenant_id,
        product_id=product.id,
        channel=channel,
        export_format=export_format,
        target_platform=product.target_platform,
        file_path=file_path,
        delivery_status=status,
        external_id=external_id,
        http_status=http_status,
        error_message=error_message[:2000],
        attempts=attempts,
        request_json=request_json or {},
        response_excerpt=response_excerpt[:2000],
        created_by=actor_id,
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    return rec


def _redact(headers: dict[str, str]) -> dict[str, str]:
    return {k: ("***" if k.lower() in _SENSITIVE_HEADERS else v) for k, v in headers.items()}


def serialize_export(rec: ListingExport) -> dict[str, Any]:
    return {
        "id": rec.id,
        "product_id": rec.product_id,
        "channel": rec.channel,
        "channel_label": CHANNEL_LABELS.get(rec.channel, rec.channel),
        "export_format": rec.export_format,
        "target_platform": rec.target_platform,
        "delivery_status": rec.delivery_status,
        "external_id": rec.external_id,
        "http_status": rec.http_status,
        "error_message": rec.error_message,
        "attempts": rec.attempts,
        "request": rec.request_json,
        "response_excerpt": rec.response_excerpt,
        "download_url": f"/api/v1/products/exports/{rec.id}/download" if rec.file_path else None,
        "created_at": rec.created_at.isoformat(),
    }


def publish_listing(
    db: Session,
    *,
    tenant_id: str,
    product_id: str,
    channel: str,
    actor_id: str,
    dry_run: bool = False,
    force: bool = False,
) -> dict[str, Any]:
    product = db.scalar(
        select(ProductDraft).where(ProductDraft.id == product_id, ProductDraft.tenant_id == tenant_id)
    )
    if product is None:
        raise ValueError("Product not found")
    if channel not in CHANNELS:
        raise ValueError(f"未知渠道 '{channel}'，可选：{', '.join(CHANNELS)}")
    # HITL stays mandatory: only a human-approved (or already exported) product may be published.
    if product.status not in ("approved", "exported"):
        raise PermissionError(
            f"商品 '{product.sku}' 当前状态 '{product.status}'，必须先通过人工审批才能上架"
        )

    if channel == "csv_file":
        if dry_run:
            return {
                "publish": None,
                "skipped": False,
                "reason": "dry_run",
                "preview": {
                    "channel": "csv_file",
                    "sku": product.sku,
                    "target_platform": product.target_platform,
                    "note": "将写出 CSV 到 exports 目录并记录 exported_file_only；dry run 不写文件",
                },
            }
        exp = export_approved_product(
            db,
            tenant_id=tenant_id,
            product_id=product.id,
            export_format="csv",
            actor_id=actor_id,
            channel="csv_file",
        )
        return {"publish": serialize_export(exp), "skipped": False, "reason": ""}

    previous = db.scalar(
        select(ListingExport)
        .where(
            ListingExport.tenant_id == tenant_id,
            ListingExport.product_id == product.id,
            ListingExport.channel == channel,
            ListingExport.delivery_status == DELIVERED,
        )
        .order_by(ListingExport.created_at.desc())
    )
    if previous is not None and not force:
        return {
            "publish": serialize_export(previous),
            "skipped": True,
            "reason": f"该商品已通过 {channel} 成功上架（external_id={previous.external_id or 'n/a'}），未重复推送；如需重推请 force=true",
        }

    payload, loc = _approved_payload(db, product, tenant_id)
    options, missing = _options_for(channel, product)
    if missing:
        if dry_run:
            # A dry run must not write anything, including "we could not send" rows.
            return {
                "publish": None,
                "skipped": False,
                "reason": "not_configured",
                "preview": {
                    **listing_preview(channel, payload),
                    "missing": missing,
                    "note": "缺凭据，真实执行时不会发送任何请求",
                },
            }
        rec = _record(
            db,
            tenant_id=tenant_id,
            product=product,
            channel=channel,
            status=NOT_CONFIGURED,
            actor_id=actor_id,
            error_message=f"缺少凭据：{', '.join(missing)}。未发送任何请求。",
        )
        return {"publish": serialize_export(rec), "skipped": False, "reason": "not_configured"}

    request, errors = build_publish_request(channel, payload=payload, loc=loc, options=options)
    if errors or request is None:
        if dry_run:
            return {
                "publish": None,
                "skipped": False,
                "reason": "rejected",
                "preview": {**listing_preview(channel, payload), "errors": errors},
            }
        rec = _record(
            db,
            tenant_id=tenant_id,
            product=product,
            channel=channel,
            status=REJECTED,
            actor_id=actor_id,
            error_message="; ".join(errors) or "无法构建平台请求",
            request_json={"errors": errors},
        )
        return {"publish": serialize_export(rec), "skipped": False, "reason": "rejected"}

    audit_request = {
        "method": request.method,
        "url": request.url,
        "headers": _redact(request.headers),
        "body": request.body,
        "docs_ref": request.docs_ref,
    }
    if dry_run:
        # Preview only: no row is written, because nothing happened.
        return {
            "publish": None,
            "skipped": False,
            "reason": "dry_run",
            "preview": audit_request,
        }

    attempts = 1
    try:
        resp = httpx.request(
            request.method,
            request.url,
            headers=request.headers,
            json=request.body,
            timeout=get_settings().publish_http_timeout_seconds,
        )
    except Exception as exc:  # noqa: BLE001 - network errors are a normal outcome here
        rec = _record(
            db,
            tenant_id=tenant_id,
            product=product,
            channel=channel,
            status=FAILED,
            actor_id=actor_id,
            error_message=f"{type(exc).__name__}: {exc}",
            attempts=attempts,
            request_json=audit_request,
        )
        return {"publish": serialize_export(rec), "skipped": False, "reason": "network_error"}

    excerpt = resp.text[:2000]
    if 200 <= resp.status_code < 300:
        body: Any = None
        try:
            body = resp.json()
        except Exception:  # noqa: BLE001 - non-JSON 2xx responses exist
            body = None
        external_id = ""
        try:
            external_id = extract_external_id(body, request.external_id_path) or ""
        except Exception:  # noqa: BLE001 - a malformed body cannot confirm anything
            external_id = ""

        verdict, detail = interpret_publish_outcome(channel, body)
        if verdict == REFUSED:
            # 200 + explicit business rejection: the platform refused it, keep its own reason.
            rec = _record(
                db,
                tenant_id=tenant_id,
                product=product,
                channel=channel,
                status=FAILED,
                actor_id=actor_id,
                http_status=resp.status_code,
                error_message=(
                    f"平台返回 HTTP {resp.status_code}，但业务状态为拒绝，商品未上架：{detail}"
                ),
                attempts=attempts,
                request_json=audit_request,
                response_excerpt=excerpt,
            )
            return {"publish": serialize_export(rec), "skipped": False, "reason": "platform_rejected"}

        # For a channel that reports a business state, acceptance must be explicit: an
        # unknown or missing state cannot be reconciled into "delivered".
        explicit_state_required = channel == "amazon_sp_api"
        confirmed = bool(external_id) and (verdict == ACCEPTED or not explicit_state_required)
        if not confirmed:
            if verdict == ACCEPTED:
                message = (
                    f"平台业务状态为 {detail}，但响应里没有可核对的编号。"
                    "请在平台后台确认执行结果。"
                )
                reason = "accepted_without_identifier"
            elif explicit_state_required:
                message = (
                    f"平台返回 HTTP {resp.status_code}，但没有给出可判定的业务状态"
                    f"（{detail or '缺少 status'}），无法确认是否上架。请在平台后台核对。"
                )
                reason = "unconfirmed_response"
            else:
                message = "平台返回 2xx，但没有返回可核对的编号。请在平台后台确认执行结果。"
                reason = "unconfirmed_response"
            rec = _record(
                db,
                tenant_id=tenant_id,
                product=product,
                channel=channel,
                status=FAILED,
                actor_id=actor_id,
                http_status=resp.status_code,
                error_message=message,
                attempts=attempts,
                request_json=audit_request,
                response_excerpt=excerpt,
            )
            return {"publish": serialize_export(rec), "skipped": False, "reason": reason}

        product.status = "exported"
        rec = _record(
            db,
            tenant_id=tenant_id,
            product=product,
            channel=channel,
            status=DELIVERED,
            actor_id=actor_id,
            http_status=resp.status_code,
            external_id=external_id,
            attempts=attempts,
            request_json=audit_request,
            response_excerpt=excerpt,
        )
        return {"publish": serialize_export(rec), "skipped": False, "reason": "delivered"}

    rec = _record(
        db,
        tenant_id=tenant_id,
        product=product,
        channel=channel,
        status=FAILED,
        actor_id=actor_id,
        http_status=resp.status_code,
        error_message=f"平台返回 HTTP {resp.status_code}：{excerpt[:500]}",
        attempts=attempts,
        request_json=audit_request,
        response_excerpt=excerpt,
    )
    return {"publish": serialize_export(rec), "skipped": False, "reason": "http_error"}


def list_exports(db: Session, *, tenant_id: str, product_id: str) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(ListingExport)
        .where(ListingExport.tenant_id == tenant_id, ListingExport.product_id == product_id)
        .order_by(ListingExport.created_at.desc())
    ).all()
    return [serialize_export(r) for r in rows]
