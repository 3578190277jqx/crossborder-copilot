"""Tests for marketplace publish: request mapping, credential honesty, and audit trail.

The point of these tests is that no code path can report "published" without a marketplace
response, and that a missing credential is recorded as `not_configured` rather than swallowed.
"""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.models.product import ListingExport, ProductDraft, ProductLocalization
from app.models.tenant import Shop, Tenant
from app.services import listing_publish_service as pub
from app.services.listing_mapper import build_publish_request

# ------------------------------------------------------------------ fixtures


@pytest.fixture()
def seeded(db_session):
    from app.seed.bootstrap import ensure_seed_data

    asyncio.run(ensure_seed_data(db_session))
    tenant = db_session.scalar(select(Tenant))
    shop = db_session.scalar(select(Shop).where(Shop.tenant_id == tenant.id))
    return db_session, tenant, shop


@pytest.fixture()
def approved_product(seeded):
    db, tenant, shop = seeded
    p = ProductDraft(
        tenant_id=tenant.id,
        shop_id=shop.id,
        sku="CB-TEST-9001",
        source_title="Portable Espresso Maker for Travel",
        source_description="Compact espresso maker.",
        category="Kitchen",
        brand="AeroBrew",
        cost_amount=26.5,
        base_price=89.99,
        currency="USD",
        weight_kg=0.8,
        stock_qty=40,
        target_platform="shopify",
        status="approved",
        compliance_status="pass",
        data_origin="simulated",
    )
    db.add(p)
    db.flush()
    db.add(
        ProductLocalization(
            tenant_id=tenant.id,
            product_id=p.id,
            language="en",
            generated_title="AeroBrew Portable Espresso Maker - Travel Coffee Press",
            bullet_points=["Brews in 90 seconds", "Fits in a backpack", "No electricity needed"],
            generated_description="Compact espresso maker for travel.",
            seo_keywords=["espresso", "travel coffee", "portable"],
        )
    )
    db.commit()
    db.refresh(p)
    return db, tenant, shop, p


def _payload(product: ProductDraft) -> tuple[dict, dict]:
    return (
        {
            "sku": product.sku,
            "brand": product.brand,
            "category": product.category,
            "base_price": product.base_price,
            "currency": product.currency,
            "weight_kg": product.weight_kg,
            "stock_qty": product.stock_qty,
            "target_platform": product.target_platform,
            "source_title": product.source_title,
        },
        {
            "language": "en",
            "generated_title": "AeroBrew Portable Espresso Maker - Travel Coffee Press",
            "bullet_points": ["Brews in 90 seconds", "Fits in a backpack"],
            "generated_description": "Compact espresso maker for travel.",
            "seo_keywords": ["espresso", "travel"],
        },
    )


# ------------------------------------------------------------------ mapper


def test_shopify_request_shape(approved_product):
    _, _, _, p = approved_product
    payload, loc = _payload(p)
    req, errors = build_publish_request(
        "shopify",
        payload=payload,
        loc=loc,
        options={"shop_domain": "acme.myshopify.com", "access_token": "shpat_x", "api_version": "2024-10"},
    )
    assert errors == []
    assert req.method == "POST"
    assert req.url == "https://acme.myshopify.com/admin/api/2024-10/products.json"
    assert req.body["product"]["status"] == "draft"  # never auto-publish
    assert req.body["product"]["variants"][0]["sku"] == p.sku
    assert req.body["product"]["variants"][0]["price"] == "89.99"
    assert req.headers["X-Shopify-Access-Token"] == "shpat_x"


def test_amazon_request_shape(approved_product):
    _, _, _, p = approved_product
    payload, loc = _payload(p)
    req, errors = build_publish_request(
        "amazon_sp_api",
        payload=payload,
        loc=loc,
        options={
            "access_token": "Atza_x",
            "seller_id": "A1SELLER",
            "marketplace_id": "ATVPDKIKX0DER",
            "endpoint": "https://sellingpartnerapi-na.amazon.com",
            "product_type": "PRODUCT",
        },
    )
    assert errors == []
    assert req.url.endswith("/listings/2021-08-01/items/A1SELLER/CB-TEST-9001?marketplaceIds=ATVPDKIKX0DER")
    attrs = req.body["attributes"]
    assert attrs["item_name"][0]["value"].startswith("AeroBrew")
    assert len(attrs["bullet_point"]) == 2
    assert attrs["list_price"][0] == {"currency": "USD", "value": 89.99, "marketplace_id": "ATVPDKIKX0DER"}


def test_mapper_rejects_zero_price(approved_product):
    _, _, _, p = approved_product
    payload, loc = _payload(p)
    payload["base_price"] = 0
    req, errors = build_publish_request("shopify", payload=payload, loc=loc, options={"shop_domain": "x", "access_token": "y"})
    assert req is None
    assert any("售价必须大于 0" in e for e in errors)


def test_mapper_rejects_title_over_ebay_limit(approved_product):
    _, _, _, p = approved_product
    payload, loc = _payload(p)
    loc = {**loc, "generated_title": "A" * 81}
    req, errors = build_publish_request("ebay", payload=payload, loc=loc, options={"access_token": "t"})
    assert req is None
    assert any("上限 80" in e for e in errors)


def test_mapper_rejects_missing_sku(approved_product):
    _, _, _, p = approved_product
    payload, loc = _payload(p)
    payload["sku"] = ""
    req, errors = build_publish_request("tiktok_shop", payload=payload, loc=loc, options={"access_token": "t"})
    assert req is None
    assert any("sku 为空" in e for e in errors)


def test_mapper_rejects_unknown_channel(approved_product):
    _, _, _, p = approved_product
    payload, loc = _payload(p)
    req, errors = build_publish_request("temu", payload=payload, loc=loc, options={})
    assert req is None
    assert "未知发布渠道" in errors[0]


# ------------------------------------------------------------------ publish


def test_publish_requires_human_approval(seeded):
    db, tenant, shop = seeded
    p = ProductDraft(
        tenant_id=tenant.id,
        shop_id=shop.id,
        sku="CB-TEST-9002",
        source_title="Unapproved",
        base_price=10.0,
        status="imported",
    )
    db.add(p)
    db.commit()

    with pytest.raises(PermissionError):
        pub.publish_listing(db, tenant_id=tenant.id, product_id=p.id, channel="csv_file", actor_id="tester")


def test_missing_credentials_recorded_as_not_configured(approved_product, monkeypatch):
    db, tenant, _, p = approved_product
    monkeypatch.setattr(get_settings(), "shopify_shop_domain", "")
    monkeypatch.setattr(get_settings(), "shopify_access_token", "")

    sent: list[str] = []
    monkeypatch.setattr(httpx, "request", lambda *a, **k: sent.append("called") or None)  # type: ignore[arg-type]

    result = pub.publish_listing(db, tenant_id=tenant.id, product_id=p.id, channel="shopify", actor_id="tester")

    assert sent == [], "must not send anything when credentials are missing"
    assert result["publish"]["delivery_status"] == pub.NOT_CONFIGURED
    assert "shop_domain" in result["publish"]["error_message"]
    assert result["publish"]["http_status"] is None
    assert p.status == "approved", "a failed publish must not mark the product as published"


def test_csv_file_channel_writes_real_file(approved_product):
    db, tenant, _, p = approved_product
    result = pub.publish_listing(db, tenant_id=tenant.id, product_id=p.id, channel="csv_file", actor_id="tester")
    rec = result["publish"]
    assert rec["delivery_status"] == pub.EXPORTED_FILE_ONLY
    assert rec["channel"] == "csv_file"
    assert rec["request"] == {}
    from pathlib import Path

    # download_url is only emitted when a file really exists
    assert rec["download_url"]
    exp = db.get(ListingExport, rec["id"])
    assert Path(exp.file_path).exists()


def test_successful_publish_records_external_id(approved_product, monkeypatch):
    db, tenant, _, p = approved_product
    monkeypatch.setattr(get_settings(), "shopify_shop_domain", "acme.myshopify.com")
    monkeypatch.setattr(get_settings(), "shopify_access_token", "shpat_secret")

    def fake_request(method, url, headers=None, json=None, timeout=None):  # noqa: A002
        assert headers["X-Shopify-Access-Token"] == "shpat_secret"
        return httpx.Response(201, json={"product": {"id": 8123456}}, request=httpx.Request(method, url))

    monkeypatch.setattr(httpx, "request", fake_request)

    result = pub.publish_listing(db, tenant_id=tenant.id, product_id=p.id, channel="shopify", actor_id="tester")
    rec = result["publish"]

    assert rec["delivery_status"] == pub.DELIVERED
    assert rec["http_status"] == 201
    assert rec["external_id"] == "8123456"
    assert p.status == "exported"
    # The token must never be persisted in the audit payload.
    assert rec["request"]["headers"]["X-Shopify-Access-Token"] == "***"
    assert "shpat_secret" not in str(rec["request"])


def test_platform_error_is_recorded_verbatim(approved_product, monkeypatch):
    db, tenant, _, p = approved_product
    monkeypatch.setattr(get_settings(), "shopify_shop_domain", "acme.myshopify.com")
    monkeypatch.setattr(get_settings(), "shopify_access_token", "shpat_secret")

    monkeypatch.setattr(
        httpx,
        "request",
        lambda method, url, **k: httpx.Response(
            422,
            json={"errors": {"title": ["is too long (maximum is 255 characters)"]}},
            request=httpx.Request(method, url),
        ),
    )

    result = pub.publish_listing(db, tenant_id=tenant.id, product_id=p.id, channel="shopify", actor_id="tester")
    rec = result["publish"]
    assert rec["delivery_status"] == pub.FAILED
    assert rec["http_status"] == 422
    assert "maximum is 255" in rec["error_message"]
    assert p.status == "approved"


def test_network_error_is_recorded(approved_product, monkeypatch):
    db, tenant, _, p = approved_product
    monkeypatch.setattr(get_settings(), "shopify_shop_domain", "acme.myshopify.com")
    monkeypatch.setattr(get_settings(), "shopify_access_token", "shpat_secret")

    def boom(*a, **k):
        raise httpx.ConnectTimeout("connection timed out")

    monkeypatch.setattr(httpx, "request", boom)

    result = pub.publish_listing(db, tenant_id=tenant.id, product_id=p.id, channel="shopify", actor_id="tester")
    assert result["publish"]["delivery_status"] == pub.FAILED
    assert "ConnectTimeout" in result["publish"]["error_message"]


def test_republish_is_skipped_without_force(approved_product, monkeypatch):
    db, tenant, _, p = approved_product
    monkeypatch.setattr(get_settings(), "shopify_shop_domain", "acme.myshopify.com")
    monkeypatch.setattr(get_settings(), "shopify_access_token", "shpat_secret")

    calls: list[int] = []

    def fake_request(method, url, **k):
        calls.append(1)
        return httpx.Response(201, json={"product": {"id": 111}}, request=httpx.Request(method, url))

    monkeypatch.setattr(httpx, "request", fake_request)

    first = pub.publish_listing(db, tenant_id=tenant.id, product_id=p.id, channel="shopify", actor_id="tester")
    second = pub.publish_listing(db, tenant_id=tenant.id, product_id=p.id, channel="shopify", actor_id="tester")

    assert first["skipped"] is False
    assert second["skipped"] is True
    assert len(calls) == 1, "a successful publish must not be re-sent without force=true"
    assert "已通过 shopify 成功上架" in second["reason"]

    third = pub.publish_listing(
        db, tenant_id=tenant.id, product_id=p.id, channel="shopify", actor_id="tester", force=True
    )
    assert third["skipped"] is False
    assert len(calls) == 2


def test_dry_run_sends_nothing_and_writes_no_row(approved_product, monkeypatch):
    db, tenant, _, p = approved_product
    monkeypatch.setattr(get_settings(), "shopify_shop_domain", "acme.myshopify.com")
    monkeypatch.setattr(get_settings(), "shopify_access_token", "shpat_secret")
    monkeypatch.setattr(httpx, "request", lambda *a, **k: pytest.fail("dry_run must not send"))

    before = len(db.scalars(select(ListingExport).where(ListingExport.product_id == p.id)).all())
    result = pub.publish_listing(
        db, tenant_id=tenant.id, product_id=p.id, channel="shopify", actor_id="tester", dry_run=True
    )
    after = len(db.scalars(select(ListingExport).where(ListingExport.product_id == p.id)).all())

    assert result["reason"] == "dry_run"
    assert result["preview"]["url"].endswith("/products.json")
    assert result["preview"]["headers"]["X-Shopify-Access-Token"] == "***"
    assert before == after


def test_dry_run_on_unconfigured_channel_writes_nothing(approved_product, monkeypatch):
    db, tenant, _, p = approved_product
    monkeypatch.setattr(get_settings(), "shopify_shop_domain", "")
    monkeypatch.setattr(get_settings(), "shopify_access_token", "")
    monkeypatch.setattr(httpx, "request", lambda *a, **k: pytest.fail("dry_run must not send"))

    before = len(db.scalars(select(ListingExport).where(ListingExport.product_id == p.id)).all())
    result = pub.publish_listing(
        db, tenant_id=tenant.id, product_id=p.id, channel="shopify", actor_id="tester", dry_run=True
    )
    after = len(db.scalars(select(ListingExport).where(ListingExport.product_id == p.id)).all())

    assert result["publish"] is None
    assert result["reason"] == "not_configured"
    assert "shop_domain" in result["preview"]["missing"]
    assert before == after, "a dry run must never write an audit row"


def test_dry_run_on_invalid_payload_writes_nothing(approved_product, monkeypatch):
    db, tenant, _, p = approved_product
    monkeypatch.setattr(get_settings(), "ebay_access_token", "token")
    p.base_price = 0.0
    db.commit()

    before = len(db.scalars(select(ListingExport).where(ListingExport.product_id == p.id)).all())
    result = pub.publish_listing(
        db, tenant_id=tenant.id, product_id=p.id, channel="ebay", actor_id="tester", dry_run=True
    )
    after = len(db.scalars(select(ListingExport).where(ListingExport.product_id == p.id)).all())

    assert result["reason"] == "rejected"
    assert any("售价" in e for e in result["preview"]["errors"])
    assert before == after


def test_dry_run_on_csv_channel_writes_nothing(approved_product):
    # Regression: the csv_file branch used to ignore dry_run and really wrote a file +
    # audit row, so "预览请求" silently published. Every channel must honour dry_run.
    db, tenant, _, p = approved_product
    before = len(db.scalars(select(ListingExport).where(ListingExport.product_id == p.id)).all())
    result = pub.publish_listing(
        db, tenant_id=tenant.id, product_id=p.id, channel="csv_file", actor_id="tester", dry_run=True
    )
    after = len(db.scalars(select(ListingExport).where(ListingExport.product_id == p.id)).all())

    assert result["publish"] is None
    assert result["reason"] == "dry_run"
    assert result["preview"]["channel"] == "csv_file"
    assert before == after, "csv dry run must not write an audit row"


def test_channel_status_never_claims_configured_without_credentials():
    statuses = {c["channel"]: c for c in pub.channel_status()}
    assert statuses["csv_file"]["configured"] is True
    for ch in ("shopify", "amazon_sp_api", "tiktok_shop", "ebay"):
        assert set(statuses[ch]) >= {"channel", "label", "configured", "missing", "note"}
        if not statuses[ch]["configured"]:
            assert statuses[ch]["missing"], f"{ch} reports unconfigured but names no missing credential"


# ------------------------------------------------------------------ P2 multi-variant + images


def _multi_variant_payload(product: ProductDraft) -> tuple[dict, dict]:
    payload, loc = _payload(product)
    payload["attributes"] = {
        "images": ["https://cdn.example.com/espresso-main.jpg"],
        "variants": [
            {
                "sku": "CB-TEST-9001-BLK",
                "option_name": "Color",
                "option_value": "Matte Black",
                "price": 89.99,
                "stock_qty": 25,
                "weight_kg": 0.62,
            },
            {
                "sku": "CB-TEST-9001-SLV",
                "option_name": "Color",
                "option_value": "Brushed Silver",
                "price": 94.99,
                "stock_qty": 15,
                "weight_kg": 0.64,
            },
        ],
    }
    return payload, loc


def test_shopify_multi_variant_and_image_draft(approved_product):
    _, _, _, p = approved_product
    payload, loc = _multi_variant_payload(p)

    s_req, s_err = build_publish_request(
        "shopify",
        payload=payload,
        loc=loc,
        options={"shop_domain": "acme.myshopify.com", "access_token": "shpat_x", "api_version": "2024-10"},
    )
    assert s_err == []
    assert s_req.body["product"]["images"] == [{"src": "https://cdn.example.com/espresso-main.jpg", "position": 1}]
    assert s_req.body["product"]["options"] == [{"name": "Color"}]
    assert len(s_req.body["product"]["variants"]) == 2
    assert s_req.body["product"]["variants"][1]["sku"] == "CB-TEST-9001-SLV"
    assert s_req.body["product"]["variants"][1]["price"] == "94.99"
    assert [v["option1"] for v in s_req.body["product"]["variants"]] == ["Matte Black", "Brushed Silver"]
    assert s_req.body["product"]["status"] == "draft"


@pytest.mark.parametrize(
    ("channel", "configured", "missing_step"),
    [
        ("amazon_sp_api", {"sp_api_seller_id": "demo", "sp_api_access_token": "fixture"}, "父子 SKU"),
        ("tiktok_shop", {"tiktok_access_token": "fixture"}, "Upload Product Image"),
        ("ebay", {"ebay_access_token": "fixture"}, "Inventory Item Group"),
    ],
)
def test_incomplete_channel_mapping_never_sends_variants(approved_product, monkeypatch, channel, configured, missing_step):
    db, tenant, _, product = approved_product
    payload, _ = _multi_variant_payload(product)
    product.attributes_json = payload["attributes"]
    db.commit()
    for key, value in configured.items():
        monkeypatch.setattr(get_settings(), key, value)
    monkeypatch.setattr(httpx, "request", lambda *args, **kwargs: pytest.fail("incomplete mapping must not send"))
    params = {"tenant_id": tenant.id, "product_id": product.id, "channel": channel, "actor_id": "tester"}

    preview = pub.publish_listing(db, **params, dry_run=True)
    assert preview["reason"] == "rejected"
    assert missing_step in " ".join(preview["preview"]["errors"])
    assert len(preview["preview"]["listing"]["variants"]) == 2
    assert "body" not in preview["preview"]
    assert not pub.list_exports(db, tenant_id=tenant.id, product_id=product.id)

    result = pub.publish_listing(db, **params)
    assert result["publish"]["delivery_status"] == pub.REJECTED
    assert result["publish"]["http_status"] is None
    assert product.status == "approved"


def test_missing_shopify_credentials_still_preview_multimedia_input(approved_product, monkeypatch):
    db, tenant, _, product = approved_product
    payload, _ = _multi_variant_payload(product)
    product.attributes_json = payload["attributes"]
    db.commit()
    monkeypatch.setattr(get_settings(), "shopify_shop_domain", "")
    monkeypatch.setattr(get_settings(), "shopify_access_token", "")
    monkeypatch.setattr(httpx, "request", lambda *args, **kwargs: pytest.fail("preview must not send"))

    preview = pub.publish_listing(
        db, tenant_id=tenant.id, product_id=product.id, channel="shopify", actor_id="tester", dry_run=True
    )

    assert preview["reason"] == "not_configured"
    assert preview["preview"]["listing"]["images"] == payload["attributes"]["images"]
    assert preview["preview"]["listing"]["variants"] == payload["attributes"]["variants"]
    assert "body" not in preview["preview"]
    assert not pub.list_exports(db, tenant_id=tenant.id, product_id=product.id)


def test_json_import_keeps_top_level_images_and_variants(client):
    login = client.post("/api/v1/auth/login", json={"email": "admin@crossborder.demo", "password": "DemoAdmin123!"})
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    images = ["https://cdn.example.com/kettle.jpg"]
    variants = [{"sku": "CB-P2-RED", "option_name": "Color", "option_value": "Red"}]
    result = client.post("/api/v1/products/import", headers=headers, json={
        "data_origin": "simulated",
        "items": [{"sku": "CB-P2-JSON", "source_title": "Travel kettle", "base_price": 20,
                   "images": images, "variants": variants}],
    })
    assert result.status_code == 200
    assert result.json()["imported_count"] == 1
    product_id = result.json()["created"][0]["id"]
    detail = client.get(f"/api/v1/products/{product_id}", headers=headers).json()
    assert detail["attributes"]["images"] == images
    assert detail["attributes"]["variants"] == variants
    assert detail["data_origin"] == "simulated"
    assert detail["status"] == "imported"


def test_shopify_cannot_flatten_different_option_names(approved_product):
    _, _, _, product = approved_product
    payload, loc = _multi_variant_payload(product)
    payload["attributes"]["variants"][1]["option_name"] = "Size"

    request, errors = build_publish_request(
        "shopify", payload=payload, loc=loc, options={"shop_domain": "acme.myshopify.com", "access_token": "fixture"}
    )

    assert request is None
    assert "同一规格" in " ".join(errors)


def test_mapper_rejects_invalid_image_url_and_duplicate_variant_sku(approved_product):
    _, _, _, p = approved_product
    payload, loc = _multi_variant_payload(p)
    payload["attributes"]["images"] = ["ftp://bad.example.com/img.png"]
    payload["attributes"]["variants"][1]["sku"] = "CB-TEST-9001-BLK"

    req, errors = build_publish_request(
        "shopify",
        payload=payload,
        loc=loc,
        options={"shop_domain": "acme.myshopify.com", "access_token": "shpat_x"},
    )
    assert req is None
    assert any("http(s)" in e for e in errors)
    assert any("重复" in e for e in errors)


def test_multi_variant_dry_run_and_fake_http_publish(approved_product, monkeypatch):
    db, tenant, _, p = approved_product
    p.attributes_json = {
        "images": ["https://cdn.example.com/espresso-main.jpg"],
        "variants": [
            {"sku": "CB-TEST-9001-BLK", "option_name": "Color", "option_value": "Black", "price": 89.99, "stock_qty": 20},
            {"sku": "CB-TEST-9001-SLV", "option_name": "Color", "option_value": "Silver", "price": 94.99, "stock_qty": 10},
        ],
    }
    db.commit()

    monkeypatch.setattr(get_settings(), "shopify_shop_domain", "acme.myshopify.com")
    monkeypatch.setattr(get_settings(), "shopify_access_token", "shpat_secret")

    # 1. dry_run preview exposes variants + images without sending HTTP
    monkeypatch.setattr(httpx, "request", lambda *a, **k: pytest.fail("dry_run must not send"))
    preview = pub.publish_listing(
        db, tenant_id=tenant.id, product_id=p.id, channel="shopify", actor_id="tester", dry_run=True
    )
    assert preview["reason"] == "dry_run"
    assert len(preview["preview"]["body"]["product"]["variants"]) == 2
    assert preview["preview"]["body"]["product"]["images"][0]["src"] == "https://cdn.example.com/espresso-main.jpg"

    # 2. Fake HTTP publish asserts sent body carries variants + images
    captured = {}

    def fake_request(method, url, headers=None, json=None, timeout=None):  # noqa: A002
        captured["json"] = json
        return httpx.Response(201, json={"product": {"id": 990011}}, request=httpx.Request(method, url))

    monkeypatch.setattr(httpx, "request", fake_request)
    res = pub.publish_listing(db, tenant_id=tenant.id, product_id=p.id, channel="shopify", actor_id="tester")
    assert res["publish"]["delivery_status"] == pub.DELIVERED
    assert res["publish"]["external_id"] == "990011"
    assert len(captured["json"]["product"]["variants"]) == 2
    assert captured["json"]["product"]["images"] == [{"src": "https://cdn.example.com/espresso-main.jpg", "position": 1}]


def test_success_http_without_draft_id_does_not_confirm_delivery(approved_product, monkeypatch):
    db, tenant, _, product = approved_product
    monkeypatch.setattr(get_settings(), "shopify_shop_domain", "acme.myshopify.com")
    monkeypatch.setattr(get_settings(), "shopify_access_token", "fixture")
    monkeypatch.setattr(httpx, "request", lambda *args, **kwargs: httpx.Response(201, json={"product": {}}))

    result = pub.publish_listing(
        db, tenant_id=tenant.id, product_id=product.id, channel="shopify", actor_id="tester"
    )

    assert result["publish"]["delivery_status"] == pub.FAILED
    assert result["publish"]["http_status"] == 201
    assert product.status == "approved"


# ------------------------------------------------------------------ Amazon business state


def _amazon_target(approved_product, monkeypatch):
    """Point the fixture product at Amazon and supply loopback-safe credentials."""
    db, tenant, _shop, product = approved_product
    product.target_platform = "amazon_sp_api"
    db.commit()
    settings = get_settings()
    monkeypatch.setattr(settings, "sp_api_access_token", "fixture-token")
    monkeypatch.setattr(settings, "sp_api_seller_id", "A1FIXTURESELLER")
    monkeypatch.setattr(settings, "sp_api_marketplace_id", "ATVPDKIKX0DER")
    return db, tenant, product


def test_amazon_200_accepted_is_recorded_as_delivered(approved_product, monkeypatch):
    db, tenant, product = _amazon_target(approved_product, monkeypatch)
    monkeypatch.setattr(
        httpx,
        "request",
        lambda *args, **kwargs: httpx.Response(
            200,
            json={"sku": product.sku, "status": "ACCEPTED", "submissionId": "sub-7f3"},
        ),
    )

    result = pub.publish_listing(
        db, tenant_id=tenant.id, product_id=product.id, channel="amazon_sp_api", actor_id="tester"
    )

    assert result["reason"] == "delivered"
    assert result["publish"]["delivery_status"] == pub.DELIVERED
    assert result["publish"]["external_id"] == "sub-7f3"
    assert result["publish"]["http_status"] == 200
    db.refresh(product)
    assert product.status == "exported"


def test_amazon_200_invalid_is_a_rejection_not_a_delivery(approved_product, monkeypatch):
    """200 + status=INVALID + a SKU used to be recorded as delivered and advanced to exported."""
    db, tenant, product = _amazon_target(approved_product, monkeypatch)
    monkeypatch.setattr(
        httpx,
        "request",
        lambda *args, **kwargs: httpx.Response(
            200,
            json={
                "sku": product.sku,
                "status": "INVALID",
                "submissionId": "sub-0bad",
                "issues": [
                    {
                        "code": "90220",
                        "message": "Invalid value for list_price",
                        "attributeNames": ["purchasable_offer"],
                    },
                    {"code": "8560", "message": "Missing required attribute"},
                ],
            },
        ),
    )

    result = pub.publish_listing(
        db, tenant_id=tenant.id, product_id=product.id, channel="amazon_sp_api", actor_id="tester"
    )

    assert result["reason"] == "platform_rejected"
    assert result["publish"]["delivery_status"] == pub.FAILED
    assert result["publish"]["http_status"] == 200
    # A refused submission returns a SKU, but it is the SKU we sent, not an accepted identifier.
    assert result["publish"]["external_id"] == ""

    message = result["publish"]["error_message"]
    assert "拒绝" in message
    assert "90220" in message and "Invalid value for list_price" in message
    assert "list_price" in message
    assert "purchasable_offer" in message
    assert "8560" in message
    assert pub.list_exports(db, tenant_id=tenant.id, product_id=product.id)[0]["reason"] == "platform_rejected"

    db.refresh(product)
    assert product.status == "approved", "a rejected listing must not advance the product"


def test_amazon_200_without_confirming_identifier_is_not_delivered(approved_product, monkeypatch):
    db, tenant, product = _amazon_target(approved_product, monkeypatch)

    monkeypatch.setattr(httpx, "request", lambda *a, **k: httpx.Response(200, json={"ok": True}))
    missing = pub.publish_listing(
        db, tenant_id=tenant.id, product_id=product.id, channel="amazon_sp_api", actor_id="tester"
    )
    assert missing["reason"] == "unconfirmed_response"
    assert missing["publish"]["delivery_status"] == pub.FAILED
    db.refresh(product)
    assert product.status == "approved"

    # A business state of ACCEPTED without any identifier still cannot be reconciled.
    monkeypatch.setattr(
        httpx, "request", lambda *a, **k: httpx.Response(200, json={"status": "ACCEPTED", "sku": product.sku})
    )
    accepted_without_id = pub.publish_listing(
        db, tenant_id=tenant.id, product_id=product.id, channel="amazon_sp_api", actor_id="tester"
    )
    assert accepted_without_id["reason"] == "accepted_without_identifier"
    assert accepted_without_id["publish"]["delivery_status"] == pub.FAILED
    db.refresh(product)
    assert product.status == "approved"


@pytest.mark.parametrize("status", ["PENDING_REVIEW", "VALID", "OK"])
def test_amazon_unknown_business_state_is_not_silently_delivered(approved_product, monkeypatch, status):
    """A status this code does not recognise must not be read as acceptance.

    The response carries a SKU, so the old identifier-only rule delivered it. Only the
    business-state check can tell that PENDING_REVIEW is neither accepted nor refused.
    """
    db, tenant, product = _amazon_target(approved_product, monkeypatch)
    monkeypatch.setattr(
        httpx,
        "request",
        lambda *args, **kwargs: httpx.Response(
            200, json={"sku": product.sku, "status": status, "submissionId": "sub-fixture"}
        ),
    )

    result = pub.publish_listing(
        db, tenant_id=tenant.id, product_id=product.id, channel="amazon_sp_api", actor_id="tester"
    )

    assert result["publish"]["delivery_status"] == pub.FAILED
    assert result["reason"] == "unconfirmed_response"
    assert status in result["publish"]["error_message"]
    db.refresh(product)
    assert product.status == "approved"


@pytest.mark.parametrize("status", ["INVALID", "VALID", "ACCEPTED", "OK"])
def test_legacy_amazon_audit_is_checked_before_claiming_previous_delivery(approved_product, monkeypatch, status):
    db, tenant, product = _amazon_target(approved_product, monkeypatch)
    product.status = "exported"
    old_response = {"sku": product.sku, "status": status}
    if status != "OK":
        old_response["submissionId"] = "old-submission"
    db.add(ListingExport(
        tenant_id=tenant.id, product_id=product.id, channel="amazon_sp_api", export_format="api",
        target_platform=product.target_platform, created_by="tester", delivery_status=pub.DELIVERED,
        external_id=product.sku, http_status=200, response_excerpt=json.dumps(old_response),
    ))
    db.commit()

    def submit(*args, **kwargs):
        assert status in {"INVALID", "VALID"}, "a potentially accepted submission must not be repeated"
        return httpx.Response(200, json={"sku": product.sku, "status": "ACCEPTED", "submissionId": "new-submission"})

    monkeypatch.setattr(httpx, "request", submit)
    result = pub.publish_listing(
        db, tenant_id=tenant.id, product_id=product.id, channel="amazon_sp_api", actor_id="tester"
    )
    if status in {"INVALID", "VALID"}:
        assert result["skipped"] is False
        assert result["publish"]["external_id"] == "new-submission"
    else:
        assert result["skipped"] is True
        expected_status = pub.DELIVERED if status == "ACCEPTED" else pub.FAILED
        assert result["publish"]["delivery_status"] == expected_status
        assert result["publish"]["external_id"] == ("old-submission" if status == "ACCEPTED" else "")
