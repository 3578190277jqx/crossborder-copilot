"""Integration tests for Auth, RBAC, Multi-tenant RAG isolation, Adapters, and Model Config encryption."""

import pytest

from app.core.security import hash_password
from app.models.knowledge import KnowledgeBase
from app.models.tenant import Shop, Tenant, User
from app.services.rag_service import ingest_document, retrieve_knowledge


def _login(client, email: str, password: str) -> str:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


def test_rbac_adapter_and_encrypted_model_config(client):
    admin_tok = _login(client, "admin@crossborder.demo", "DemoAdmin123!")
    op_tok = _login(client, "operator@crossborder.demo", "DemoOperator123!")

    # Adapters never fake live connections
    adp_res = client.get("/api/v1/adapters", headers={"Authorization": f"Bearer {admin_tok}"})
    assert adp_res.status_code == 200
    adapters = {a["provider_id"]: a for a in adp_res.json()}
    assert adapters["mock_erp"]["mode"] == "simulated"
    assert adapters["shopify"]["is_configured"] is False
    assert adapters["amazon_sp_api"]["mode"] == "unconfigured"

    # Encrypted API key storage + masked readback
    up_res = client.post(
        "/api/v1/models/configs",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={
            "provider": "deepseek",
            "display_name": "DeepSeek API",
            "model_name": "deepseek-chat",
            "base_url": "https://api.deepseek.com/v1",
            "api_key": "sk-secret-deepseek-998877",
        },
    )
    assert up_res.status_code == 200

    # Operator cannot upsert model keys
    op_up = client.post(
        "/api/v1/models/configs",
        headers={"Authorization": f"Bearer {op_tok}"},
        json={"provider": "deepseek", "display_name": "x", "model_name": "y"},
    )
    assert op_up.status_code == 403

    models = client.get("/api/v1/models", headers={"Authorization": f"Bearer {admin_tok}"}).json()
    ds = next(m for m in models if m["provider"] == "deepseek")
    assert ds["has_api_key"] is True
    assert "998877" not in ds["api_key_masked"] or "****" in ds["api_key_masked"]
    assert ds["api_key_masked"] != "sk-secret-deepseek-998877"


@pytest.mark.asyncio
async def test_multi_tenant_rag_isolation(client, db_session):
    # Create a second isolated tenant B with confidential policy text
    tenant_b = Tenant(name="Rival Tenant B", slug="tenant-b-isolated", base_currency="USD", data_mode="simulated")
    db_session.add(tenant_b)
    db_session.flush()
    shop_b = Shop(tenant_id=tenant_b.id, name="Tenant B Shop", platform="mock_erp")
    db_session.add(shop_b)
    db_session.flush()
    kb_b = KnowledgeBase(tenant_id=tenant_b.id, name="Tenant B Secret KB", embedding_model="local_ngram:256")
    db_session.add(kb_b)
    db_session.flush()
    user_b = User(
        tenant_id=tenant_b.id,
        email="admin@tenantb.demo",
        full_name="B Admin",
        password_hash=hash_password("PassB123!"),
        role="admin",
        shop_ids=[shop_b.id],
    )
    db_session.add(user_b)
    db_session.commit()

    await ingest_document(
        db_session,
        tenant_id=tenant_b.id,
        kb_id=kb_b.id,
        title="Tenant B Confidential VIP Warranty",
        filename="secret_b.md",
        file_bytes=b"SECRET_TENANT_B_TOKEN: VIP warranty lasts 999 years exclusively for Tenant B.",
        override_embed_provider="local_ngram",
    )

    # Search from Tenant A (demo-enterprise) must NEVER return Tenant B's doc
    from sqlalchemy import select
    tenant_a = db_session.scalar(select(Tenant).where(Tenant.slug == "demo-enterprise"))
    hits_a = await retrieve_knowledge(
        db_session,
        tenant_id=tenant_a.id,
        query="SECRET_TENANT_B_TOKEN VIP warranty 999 years",
        top_k=5,
        override_embed_provider="local_ngram",
    )
    assert all("SECRET_TENANT_B_TOKEN" not in h["content"] for h in hits_a)

    # Search from Tenant B finds it cleanly
    hits_b = await retrieve_knowledge(
        db_session,
        tenant_id=tenant_b.id,
        query="SECRET_TENANT_B_TOKEN VIP warranty",
        top_k=3,
        override_embed_provider="local_ngram",
    )
    assert len(hits_b) >= 1
    assert "SECRET_TENANT_B_TOKEN" in hits_b[0]["content"]


def test_products_import_status_filter_and_attributes_readback(client):
    op_tok = _login(client, "operator@crossborder.demo", "DemoOperator123!")
    h = {"Authorization": f"Bearer {op_tok}"}

    imp = client.post(
        "/api/v1/products/import",
        headers=h,
        json={
            "data_origin": "manual_import",
            "items": [
                {
                    "sku": "CB-VAR-8801",
                    "source_title": "Travel Grinder Multi-Variant",
                    "base_price": 49.99,
                    "currency": "USD",
                    "target_platform": "shopify",
                    "target_languages": ["en"],
                    "attributes": {
                        "images": ["https://cdn.example.com/grinder-main.jpg"],
                        "variants": [
                            {"sku": "CB-VAR-8801-BLK", "option_name": "Color", "option_value": "Black", "price": 49.99, "stock_qty": 20},
                            {"sku": "CB-VAR-8801-WHT", "option_name": "Color", "option_value": "White", "price": 52.99, "stock_qty": 15},
                        ],
                    },
                }
            ],
        },
    )
    assert imp.status_code == 200, imp.text
    assert imp.json()["imported_count"] == 1
    pid = imp.json()["created"][0]["id"]

    filtered_ok = client.get("/api/v1/products?status=imported", headers=h)
    assert filtered_ok.status_code == 200
    assert any(p["sku"] == "CB-VAR-8801" for p in filtered_ok.json())

    filtered_none = client.get("/api/v1/products?status=rejected", headers=h)
    assert filtered_none.status_code == 200
    assert all(p["sku"] != "CB-VAR-8801" for p in filtered_none.json())

    detail = client.get(f"/api/v1/products/{pid}", headers=h)
    assert detail.status_code == 200
    body = detail.json()
    assert body["updated_at"]
    assert body["attributes"]["images"] == ["https://cdn.example.com/grinder-main.jpg"]
    assert len(body["attributes"]["variants"]) == 2
