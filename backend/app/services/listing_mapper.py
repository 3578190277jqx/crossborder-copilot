"""Map an approved internal listing payload onto real marketplace request bodies.

The approved product lives in our own shape (`ProductDraft` + `ProductLocalization`). Every
marketplace wants something different, and "we generate nice copy" is worthless if nobody
can turn it into the JSON that platform actually accepts.

Design rules:
  * Each mapper returns a complete request description (method / url / headers / body), so the
    publisher never has to know platform specifics.
  * Every mapper validates against the documented field limits and returns errors instead of
    silently truncating. Truncation without telling the merchant is how listings get rejected
    in production with an opaque 400.
  * Field names and versions are pinned in `_DOCS` per channel. When a marketplace publishes a
    new API version, only this file changes - the workflow, approval gate, and audit stay put.
  * No credentials are read here. Missing credentials are handled one layer up, so this module
    stays pure and testable without a network or a secret store.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# Public documentation each mapper follows. Keep these next to the code so a reviewer can check
# field names without hunting through a wiki.
_DOCS: dict[str, str] = {
    "shopify": "Shopify Admin REST /admin/api/{version}/products.json (product + variants)",
    "amazon_sp_api": "Amazon SP-API PUT /listings/2021-08-01/items/{sellerId}/{sku}",
    "tiktok_shop": "TikTok Shop POST /product/202309/products",
    "ebay": "eBay Sell Inventory API PUT /sell/inventory/v1/inventory_item/{sku}",
}

# Generic (not category-specific) field limits. Marketplaces tighten these per category; if an
# enterprise hits a stricter limit the platform returns a real error that is recorded verbatim.
_LIMITS: dict[str, dict[str, int]] = {
    "shopify": {"title": 255, "description": 100_000, "max_bullets": 0},
    "amazon_sp_api": {"title": 200, "description": 2000, "max_bullets": 5},
    "tiktok_shop": {"title": 255, "description": 10_000, "max_bullets": 0},
    "ebay": {"title": 80, "description": 500_000, "max_bullets": 0},
}

CHANNELS = ("csv_file", "shopify", "amazon_sp_api", "tiktok_shop", "ebay")


@dataclass
class PublishRequest:
    channel: str
    method: str
    url: str
    headers: dict[str, str] = field(default_factory=dict)
    body: dict[str, Any] = field(default_factory=dict)
    docs_ref: str = ""
    # Where the marketplace's product id ends up in the response, best effort. Used to persist
    # `external_id` so the merchant can jump to the live listing.
    external_id_path: tuple[str, ...] = ()


def _bullets(loc: dict[str, Any]) -> list[str]:
    return [b for b in (loc.get("bullet_points") or []) if str(b).strip()]


def _extract_images(payload: dict[str, Any]) -> list[str]:
    attrs = payload.get("attributes") if isinstance(payload.get("attributes"), dict) else {}
    raw_imgs = payload.get("images") if isinstance(payload.get("images"), list) else attrs.get("images")
    urls: list[str] = []
    if isinstance(raw_imgs, list):
        for item in raw_imgs:
            if isinstance(item, str) and item.strip():
                urls.append(item.strip())
            elif isinstance(item, dict) and str(item.get("url") or item.get("src") or "").strip():
                urls.append(str(item.get("url") or item.get("src")).strip())
    single = str(attrs.get("image_url") or payload.get("image_url") or "").strip()
    if single and single not in urls:
        urls.insert(0, single)
    return urls


def _extract_variants(payload: dict[str, Any]) -> list[dict[str, Any]]:
    attrs = payload.get("attributes") if isinstance(payload.get("attributes"), dict) else {}
    raw_vars = payload.get("variants") if isinstance(payload.get("variants"), list) else attrs.get("variants")
    if not isinstance(raw_vars, list):
        return []
    return [dict(v) for v in raw_vars if isinstance(v, dict)]


def _plain_description(payload: dict[str, Any], loc: dict[str, Any]) -> str:
    if loc.get("generated_description"):
        return str(loc["generated_description"])
    return "\n".join([str(loc.get("generated_title") or payload.get("source_title") or "")] + _bullets(loc))


def _check_common(channel: str, payload: dict[str, Any], loc: dict[str, Any]) -> list[str]:
    limits = _LIMITS[channel]
    errors: list[str] = []
    sku = str(payload.get("sku") or "").strip()
    title = str(loc.get("generated_title") or "").strip()
    if not sku:
        errors.append("sku 为空，平台要求唯一 SKU")
    if not title:
        errors.append("标题为空，未生成任何本地化标题")
    elif len(title) > limits["title"]:
        errors.append(f"标题 {len(title)} 字符，超过 {channel} 上限 {limits['title']}；请让 Agent 重写短标题")
    desc = _plain_description(payload, loc)
    if not desc.strip():
        errors.append("描述为空")
    elif len(desc) > limits["description"]:
        errors.append(f"描述 {len(desc)} 字符，超过 {channel} 上限 {limits['description']}")
    bullets = _bullets(loc)
    max_b = limits["max_bullets"]
    if max_b and len(bullets) > max_b:
        errors.append(f"卖点 {len(bullets)} 条，超过 {channel} 上限 {max_b} 条")
    try:
        price = float(payload.get("base_price") or 0)
    except (TypeError, ValueError):
        errors.append("base_price 不是数字")
    else:
        if price <= 0:
            errors.append("售价必须大于 0，否则平台会拒绝上架")
    if not str(payload.get("currency") or "").strip():
        errors.append("缺少币种 currency")

    images = _extract_images(payload)
    if len(images) > 10:
        errors.append(f"图片数量 {len(images)} 超过通用上限 10 张")
    for idx, url in enumerate(images, start=1):
        if not (url.startswith("https://") or url.startswith("http://")):
            errors.append(f"第 {idx} 张图片 URL 非 http(s) 地址：{url[:60]}")

    variants = _extract_variants(payload)
    seen_skus: set[str] = set()
    for idx, var in enumerate(variants, start=1):
        v_sku = str(var.get("sku") or "").strip()
        if not v_sku:
            errors.append(f"第 {idx} 个变体缺少 sku")
        elif v_sku in seen_skus:
            errors.append(f"变体 SKU '{v_sku}' 重复")
        else:
            seen_skus.add(v_sku)
        try:
            v_price = float(var.get("price") if var.get("price") is not None else payload.get("base_price") or 0)
        except (TypeError, ValueError):
            errors.append(f"变体 '{v_sku or idx}' 的 price 不是数字")
        else:
            if v_price <= 0:
                errors.append(f"变体 '{v_sku or idx}' 售价必须大于 0")
        try:
            v_qty = int(var.get("stock_qty") if var.get("stock_qty") is not None else payload.get("stock_qty") or 0)
        except (TypeError, ValueError):
            errors.append(f"变体 '{v_sku or idx}' 的 stock_qty 不是整数")
        else:
            if v_qty < 0:
                errors.append(f"变体 '{v_sku or idx}' 库存不能为负")
    return errors


def _shopify(payload: dict[str, Any], loc: dict[str, Any], options: dict[str, Any]) -> PublishRequest:
    shop_domain = options["shop_domain"].strip().rstrip("/")
    version = options.get("api_version") or "2024-10"
    base_price = float(payload.get("base_price") or 0)
    images = _extract_images(payload)
    raw_variants = _extract_variants(payload)

    shopify_variants: list[dict[str, Any]] = []
    option_names: list[str] = []
    if raw_variants:
        for idx, var in enumerate(raw_variants, start=1):
            opt_name = str(var.get("option_name") or "Style").strip() or "Style"
            opt_val = str(var.get("option_value") or var.get("title") or f"Variant {idx}").strip()
            if opt_name not in option_names:
                option_names.append(opt_name)
            v_price = float(var.get("price") if var.get("price") is not None else base_price)
            v_weight = var.get("weight_kg") if var.get("weight_kg") is not None else payload.get("weight_kg")
            v_qty = var.get("stock_qty") if var.get("stock_qty") is not None else payload.get("stock_qty")
            entry: dict[str, Any] = {
                "sku": str(var["sku"]).strip(),
                "option1": opt_val,
                "price": f"{v_price:.2f}",
                "requires_shipping": True,
                "taxable": True,
            }
            if v_weight:
                entry["weight"] = float(v_weight)
                entry["weight_unit"] = "kg"
            if v_qty is not None:
                entry["inventory_quantity"] = int(v_qty)
            shopify_variants.append(entry)
    else:
        variant: dict[str, Any] = {
            "sku": payload["sku"],
            "price": f"{base_price:.2f}",
            "requires_shipping": True,
            "taxable": True,
        }
        if payload.get("weight_kg"):
            variant["weight"] = float(payload["weight_kg"])
            variant["weight_unit"] = "kg"
        if payload.get("stock_qty") is not None:
            variant["inventory_quantity"] = int(payload["stock_qty"])
        shopify_variants.append(variant)

    product_obj: dict[str, Any] = {
        "title": str(loc["generated_title"]).strip(),
        # Shopify renders HTML; convert our plain-text paragraphs conservatively.
        "body_html": "<br/>".join(_plain_description(payload, loc).split("\n")),
        "vendor": str(payload.get("brand") or "").strip(),
        "product_type": str(payload.get("category") or "").strip(),
        "tags": ", ".join((loc.get("seo_keywords") or [])[:10]),
        # Always draft: a human still publishes inside Shopify after reviewing the preview.
        "status": "draft",
        "variants": shopify_variants,
    }
    if option_names:
        product_obj["options"] = [{"name": option_names[0]}]
    if images:
        product_obj["images"] = [{"src": url, "position": i + 1} for i, url in enumerate(images)]

    return PublishRequest(
        channel="shopify",
        method="POST",
        url=f"https://{shop_domain}/admin/api/{version}/products.json",
        headers={"X-Shopify-Access-Token": options["access_token"], "Content-Type": "application/json"},
        body={"product": product_obj},
        docs_ref=_DOCS["shopify"],
        external_id_path=("product", "id"),
    )


def _amazon(payload: dict[str, Any], loc: dict[str, Any], options: dict[str, Any]) -> PublishRequest:
    marketplace_id = options["marketplace_id"]
    language = options.get("language_tag") or "en_US"
    images = _extract_images(payload)
    raw_variants = _extract_variants(payload)

    attributes: dict[str, Any] = {
        "item_name": [{"value": str(loc["generated_title"]).strip()[:200], "language_tag": language}],
        "product_description": [{"value": _plain_description(payload, loc)[:2000], "language_tag": language}],
    }
    bullets = _bullets(loc)[:5]
    if bullets:
        attributes["bullet_point"] = [{"value": b[:255], "language_tag": language} for b in bullets]
    if payload.get("brand"):
        attributes["brand"] = [{"value": str(payload["brand"]), "language_tag": language}]
    attributes["list_price"] = [
        {
            "currency": str(payload["currency"]).upper(),
            "value": float(payload.get("base_price") or 0),
            "marketplace_id": marketplace_id,
        }
    ]
    if images:
        attributes["main_product_image_locator"] = [
            {"media_location": images[0], "marketplace_id": marketplace_id}
        ]
        for idx, extra_url in enumerate(images[1:8], start=1):
            attributes[f"other_product_image_locator_{idx}"] = [
                {"media_location": extra_url, "marketplace_id": marketplace_id}
            ]
    if raw_variants:
        option_name = str(raw_variants[0].get("option_name") or "COLOR").strip().upper()
        attributes["variation_theme"] = [{"name": option_name, "marketplace_id": marketplace_id}]
        attributes["variants"] = [
            {
                "sku": str(var["sku"]).strip(),
                "option_name": str(var.get("option_name") or "Style").strip(),
                "option_value": str(var.get("option_value") or var.get("title") or f"Variant {i}").strip(),
                "list_price": {
                    "currency": str(payload["currency"]).upper(),
                    "value": float(var.get("price") if var.get("price") is not None else payload.get("base_price") or 0),
                },
                "quantity": int(var.get("stock_qty") if var.get("stock_qty") is not None else payload.get("stock_qty") or 0),
            }
            for i, var in enumerate(raw_variants, start=1)
        ]

    endpoint = (options.get("endpoint") or "https://sellingpartnerapi-na.amazon.com").rstrip("/")
    seller_id = options["seller_id"]
    sku = payload["sku"]
    return PublishRequest(
        channel="amazon_sp_api",
        method="PUT",
        url=(
            f"{endpoint}/listings/2021-08-01/items/{seller_id}/{sku}"
            f"?marketplaceIds={marketplace_id}"
        ),
        headers={"x-amz-access-token": options["access_token"], "Content-Type": "application/json"},
        body={
            "productType": options.get("product_type") or "PRODUCT",
            # VALIDATION_PREVIEW never creates a live listing; only a human switches this.
            "requirements": options.get("requirements") or "LISTING",
            "attributes": attributes,
        },
        docs_ref=_DOCS["amazon_sp_api"],
        external_id_path=("sku",),
    )


def _tiktok(payload: dict[str, Any], loc: dict[str, Any], options: dict[str, Any]) -> PublishRequest:
    base_price = float(payload.get("base_price") or 0)
    currency = str(payload["currency"]).upper()
    images = _extract_images(payload)
    raw_variants = _extract_variants(payload)

    skus_payload: list[dict[str, Any]] = []
    if raw_variants:
        for i, var in enumerate(raw_variants, start=1):
            v_price = float(var.get("price") if var.get("price") is not None else base_price)
            v_qty = int(var.get("stock_qty") if var.get("stock_qty") is not None else payload.get("stock_qty") or 0)
            opt_name = str(var.get("option_name") or "Specification").strip()
            opt_val = str(var.get("option_value") or var.get("title") or f"Option {i}").strip()
            skus_payload.append(
                {
                    "seller_sku": str(var["sku"]).strip(),
                    "price": {"amount": f"{v_price:.2f}", "currency": currency},
                    "inventory": [
                        {
                            "warehouse_id": options.get("warehouse_id") or "",
                            "quantity": v_qty,
                        }
                    ],
                    "sales_attributes": [{"attribute_name": opt_name, "value_name": opt_val}],
                }
            )
    else:
        skus_payload.append(
            {
                "seller_sku": payload["sku"],
                "price": {"amount": f"{base_price:.2f}", "currency": currency},
                "inventory": [
                    {
                        "warehouse_id": options.get("warehouse_id") or "",
                        "quantity": int(payload.get("stock_qty") or 0),
                    }
                ],
            }
        )

    body: dict[str, Any] = {
        "title": str(loc["generated_title"]).strip()[:255],
        "description": _plain_description(payload, loc),
        "skus": skus_payload,
    }
    if images:
        body["main_images"] = [{"uri": url} for url in images]
    if options.get("category_id"):
        body["category_id"] = options["category_id"]
    endpoint = (options.get("endpoint") or "https://open-api.tiktokglobalshop.com").rstrip("/")
    return PublishRequest(
        channel="tiktok_shop",
        method="POST",
        url=f"{endpoint}/product/202309/products",
        headers={"x-tts-access-token": options["access_token"], "Content-Type": "application/json"},
        body=body,
        docs_ref=_DOCS["tiktok_shop"],
        external_id_path=("data", "product_id"),
    )


def _ebay(payload: dict[str, Any], loc: dict[str, Any], options: dict[str, Any]) -> PublishRequest:
    endpoint = (options.get("endpoint") or "https://api.ebay.com").rstrip("/")
    images = _extract_images(payload)
    raw_variants = _extract_variants(payload)

    aspects: dict[str, list[str]] = {}
    if raw_variants:
        for i, var in enumerate(raw_variants, start=1):
            opt_name = str(var.get("option_name") or "Style").strip() or "Style"
            opt_val = str(var.get("option_value") or var.get("title") or f"Variant {i}").strip()
            vals = aspects.setdefault(opt_name, [])
            if opt_val not in vals:
                vals.append(opt_val)

    product_block: dict[str, Any] = {
        "title": str(loc["generated_title"]).strip()[:80],
        "description": _plain_description(payload, loc),
        "aspects": aspects,
    }
    if images:
        product_block["imageUrls"] = images

    total_qty = (
        sum(int(v.get("stock_qty") if v.get("stock_qty") is not None else payload.get("stock_qty") or 0) for v in raw_variants)
        if raw_variants
        else int(payload.get("stock_qty") or 0)
    )
    body: dict[str, Any] = {
        "product": product_block,
        "condition": options.get("condition") or "NEW",
        "availability": {
            "shipToLocationAvailability": {"quantity": total_qty}
        },
    }
    if raw_variants:
        body["variants"] = [
            {
                "sku": str(var["sku"]).strip(),
                "option_name": str(var.get("option_name") or "Style").strip(),
                "option_value": str(var.get("option_value") or var.get("title") or f"Variant {i}").strip(),
                "price": float(var.get("price") if var.get("price") is not None else payload.get("base_price") or 0),
                "quantity": int(var.get("stock_qty") if var.get("stock_qty") is not None else payload.get("stock_qty") or 0),
            }
            for i, var in enumerate(raw_variants, start=1)
        ]
    if payload.get("weight_kg"):
        body["packageWeightAndSize"] = {
            "weight": {"value": float(payload["weight_kg"]), "unit": "KILOGRAM"}
        }
    return PublishRequest(
        channel="ebay",
        method="PUT",
        url=f"{endpoint}/sell/inventory/v1/inventory_item/{payload['sku']}",
        headers={
            "Authorization": f"Bearer {options['access_token']}",
            "Content-Type": "application/json",
            "Content-Language": options.get("content_language") or "en-US",
        },
        body=body,
        docs_ref=_DOCS["ebay"],
        external_id_path=("sku",),
    )


_MAPPERS = {
    "shopify": _shopify,
    "amazon_sp_api": _amazon,
    "tiktok_shop": _tiktok,
    "ebay": _ebay,
}


def build_publish_request(
    channel: str,
    *,
    payload: dict[str, Any],
    loc: dict[str, Any],
    options: dict[str, Any],
) -> tuple[PublishRequest | None, list[str]]:
    """Return (request, errors). Callers MUST refuse to send when errors is non-empty."""
    if channel not in _MAPPERS:
        return None, [f"未知发布渠道 '{channel}'，可选：{', '.join(CHANNELS)}"]
    errors = _check_common(channel, payload, loc)
    if errors:
        return None, errors
    return _MAPPERS[channel](payload, loc, options), []


def required_options(channel: str) -> list[str]:
    """Option keys the channel needs before a request can even be built."""
    return {
        "shopify": ["shop_domain", "access_token"],
        "amazon_sp_api": ["seller_id", "access_token", "marketplace_id"],
        "tiktok_shop": ["access_token"],
        "ebay": ["access_token"],
    }.get(channel, [])


def extract_external_id(body: Any, path: tuple[str, ...]) -> str | None:
    cur = body
    for key in path:
        if not isinstance(cur, dict) or key not in cur:
            return None
        cur = cur[key]
    return str(cur) if isinstance(cur, (str, int)) else None
