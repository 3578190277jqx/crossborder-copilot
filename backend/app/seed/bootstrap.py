"""Idempotent seed data generator for CrossBorder Copilot (strictly tagged data_origin='simulated')."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_password
from app.models.commerce import Order, OrderItem, Shipment
from app.models.knowledge import KnowledgeBase, KnowledgeDocument
from app.models.product import ProductDraft
from app.models.support import CustomerMessage, CustomerSession
from app.models.tenant import ModelProviderConfig, Shop, Tenant, User
from app.services.rag_service import ingest_document
from app.skills.registry import skills_registry


KB_DOCS: list[dict[str, str]] = [
    {
        "title": "After-Sales & Return Policy (US/EU)",
        "file_name": "after_sales_return_policy.md",
        "category": "after_sales",
        "language": "en",
        "content": (
            "# CrossBorder Demo Store — After-Sales & Return Policy\n\n"
            "## Standard 30-Day Return Window\n"
            "Customers may return unopened and unused items within 30 days of delivery in original packaging for a full product refund.\n\n"
            "## Defective or Damaged on Arrival (DOA)\n"
            "If an item arrives damaged or stops functioning within 90 days under normal household use, customers are eligible for a free replacement or prepaid return label once photo/video evidence is verified by support.\n\n"
            "## Non-Returnable & Refund Escalation Rules\n"
            "Orders over $50 USD or disputes involving customs refusal require human specialist approval before refund issuance. AI assistants must never promise instant refunds without review.\n"
        ),
    },
    {
        "title": "Global Logistics & Customs Delivery SLA",
        "file_name": "global_logistics_sla.md",
        "category": "logistics",
        "language": "en",
        "content": (
            "# Global Logistics & Shipping Policy\n\n"
            "## Dispatch Time\n"
            "All in-stock orders are dispatched within 24–48 business hours (excluding weekends and public holidays).\n\n"
            "## Transit Estimates\n"
            "- United States (USPS Priority / YunExpress US Direct): 6–10 business days.\n"
            "- European Union (DHL Paket / DPD): 7–12 business days (IOSS VAT pre-cleared for orders under EUR 150).\n"
            "- Japan (Sagawa Express): 4–7 business days.\n\n"
            "## Customs Delays & Lost Parcels\n"
            "If tracking shows no movement for more than 5 business days or customs clearance exceeds 4 days, open a carrier trace ticket and notify the customer proactively.\n"
        ),
    },
    {
        "title": "Product FAQ — AeroBrew Portable Espresso & Camping Gear",
        "file_name": "product_faq.md",
        "category": "product_info",
        "language": "multi",
        "content": (
            "# Product FAQ & Technical Support\n\n"
            "## AeroBrew Portable Espresso Maker (SKU: CB-ELEC-001)\n"
            "- Battery & Charging: Built-in 7500mAh USB-C rechargeable battery. Full charge takes 2.5 hours via 5V/2A adapter and brews up to 4 hot water shots or 50 cold-water extractions.\n"
            "- Capsule Compatibility: Compatible with Nespresso OriginalLine capsules and ground coffee (max 8g).\n"
            "- Error Blinking Red Light: Indicates water chamber is empty or below minimum fill line. Refill with clean water before double-pressing power.\n\n"
            "## Solar Camping Lantern (SKU: CB-OUT-003)\n"
            "- Uses a built-in LiFePO4 battery (UN38.3 certified for air/sea freight declarations).\n"
            "- IPX5 splash-resistant for outdoor rain, not submersible.\n"
        ),
    },
    {
        "title": "客服升级处理规范 (Internal CS Escalation SOP)",
        "file_name": "cs_escalation_sop.md",
        "category": "sop",
        "language": "zh",
        "content": (
            "# 客服人工升级与合规 SOP\n\n"
            "1. 任何涉及退款、部分赔付、质量索赔或物流丢失赔付的请求，必须创建人工审批工单，严禁 AI 自动承诺退款完成。\n"
            "2. 客户情绪愤怒、提及法律投诉或索赔超过阈值时，立即标记需人工接管 (`requires_human_handoff = true`)。\n"
            "3. 回答中涉及到订单状态与物流单号时，必须先调用 `order-status-query` 与 `logistics-tracking` 工具核实，禁止凭记忆编造单号或时间。\n"
        ),
    },
]


async def ensure_seed_data(db: Session, override_embed_provider: str | None = None) -> dict[str, str]:
    """Seeds demo tenant, users, simulated catalog, orders, and KB documents if missing."""
    skills_registry.sync_to_db(db)

    existing_tenant = db.scalar(select(Tenant).where(Tenant.slug == "demo-enterprise"))
    if existing_tenant:
        shop = db.scalar(select(Shop).where(Shop.tenant_id == existing_tenant.id))
        return {"tenant_id": existing_tenant.id, "shop_id": shop.id if shop else ""}

    settings = get_settings()

    tenant = Tenant(
        name="AeroBrew CrossBorder Co. (Simulated Demo)",
        slug="demo-enterprise",
        base_currency="USD",
        data_mode="simulated",
    )
    db.add(tenant)
    db.flush()

    us_shop = Shop(
        tenant_id=tenant.id,
        name="AeroBrew US Flagship (Simulated)",
        platform="mock_erp",
        market_region="US",
        default_currency="USD",
        adapter_status="simulated_ready",
        config_json={"target_export_platform": "shopify"},
    )
    eu_shop = Shop(
        tenant_id=tenant.id,
        name="AeroBrew EU Store (Simulated)",
        platform="mock_erp",
        market_region="DE",
        default_currency="EUR",
        adapter_status="simulated_ready",
        config_json={"target_export_platform": "amazon"},
    )
    db.add_all([us_shop, eu_shop])
    db.flush()

    users = [
        User(
            tenant_id=tenant.id,
            email="admin@crossborder.demo",
            full_name="Lin Wei (Admin)",
            password_hash=hash_password("DemoAdmin123!"),
            role="admin",
            shop_ids=[us_shop.id, eu_shop.id],
        ),
        User(
            tenant_id=tenant.id,
            email="reviewer@crossborder.demo",
            full_name="Sarah Chen (Reviewer)",
            password_hash=hash_password("DemoReviewer123!"),
            role="reviewer",
            shop_ids=[us_shop.id, eu_shop.id],
        ),
        User(
            tenant_id=tenant.id,
            email="operator@crossborder.demo",
            full_name="Alex Zhang (Operator)",
            password_hash=hash_password("DemoOperator123!"),
            role="operator",
            shop_ids=[us_shop.id, eu_shop.id],
        ),
        User(
            tenant_id=tenant.id,
            email="cs@crossborder.demo",
            full_name="Emma Liu (CS Specialist)",
            password_hash=hash_password("DemoCS123!"),
            role="cs_agent",
            shop_ids=[us_shop.id, eu_shop.id],
        ),
    ]
    db.add_all(users)

    # Model provider templates
    db.add_all(
        [
            ModelProviderConfig(
                tenant_id=tenant.id,
                provider="ollama",
                display_name="Local Ollama (qwen2.5:7b + bge-m3)",
                model_name=settings.default_llm_model,
                embedding_model=settings.default_embedding_model,
                base_url=settings.ollama_base_url,
                is_active_chat=True,
                is_active_embedding=True,
                last_test_status="configured_local",
                last_test_message="Default local Ollama runtime",
            ),
            ModelProviderConfig(
                tenant_id=tenant.id,
                provider="deepseek",
                display_name="DeepSeek API",
                model_name="deepseek-chat",
                base_url=settings.deepseek_base_url,
                is_active_chat=False,
                is_active_embedding=False,
                last_test_status="unconfigured",
                last_test_message="Add DEEPSEEK_API_KEY in Model Config to enable",
            ),
            ModelProviderConfig(
                tenant_id=tenant.id,
                provider="openai",
                display_name="OpenAI API",
                model_name="gpt-4o-mini",
                embedding_model="text-embedding-3-small",
                base_url=settings.openai_base_url,
                is_active_chat=False,
                is_active_embedding=False,
                last_test_status="unconfigured",
                last_test_message="Add OPENAI_API_KEY in Model Config to enable",
            ),
            ModelProviderConfig(
                tenant_id=tenant.id,
                provider="gemini",
                display_name="Google Gemini API",
                model_name="gemini-2.5-flash",
                embedding_model="text-embedding-004",
                is_active_chat=False,
                is_active_embedding=False,
                last_test_status="unconfigured",
                last_test_message="Add GEMINI_API_KEY in Model Config to enable",
            ),
        ]
    )

    # Seed simulated products
    products = [
        ProductDraft(
            tenant_id=tenant.id,
            shop_id=us_shop.id,
            sku="CB-ELEC-001",
            source_title="便携式迷你浓缩咖啡机 车载家用USB-C充电 20Bar高压",
            source_description="20Bar高压萃取，7500mAh大容量电池，兼容咖啡粉与Nespresso胶囊，净重620g，适合露营与自驾。",
            category="Kitchen & Travel Appliances",
            brand="AeroBrew",
            cost_amount=26.5,
            base_price=89.99,
            currency="USD",
            weight_kg=0.62,
            stock_qty=145,
            safety_stock=40,
            target_platform="shopify",
            target_languages=["en", "de", "ja"],
            status="imported",
            data_origin="simulated",
        ),
        ProductDraft(
            tenant_id=tenant.id,
            shop_id=us_shop.id,
            sku="CB-HOME-002",
            source_title="人体工学记忆棉护腰靠垫 透气网布办公汽车腰枕",
            source_description="高密度慢回弹记忆棉，可拆洗3D透气网布外套，双翼包裹支撑腰椎。",
            category="Home & Office Ergonomics",
            brand="AeroRest",
            cost_amount=7.8,
            base_price=34.99,
            currency="USD",
            weight_kg=0.68,
            stock_qty=16,
            safety_stock=25,
            target_platform="amazon",
            target_languages=["en", "de"],
            status="imported",
            data_origin="simulated",
        ),
        ProductDraft(
            tenant_id=tenant.id,
            shop_id=us_shop.id,
            sku="CB-OUT-003",
            source_title="太阳能折叠露营灯 LiFePO4磷酸铁锂电池 IPX5防水应急灯",
            source_description="内置LiFePO4锂电池支持太阳能和Type-C充电，IPX5防水，适合露营应急照明。",
            category="Outdoor & Camping",
            brand="TrailSpark",
            cost_amount=9.2,
            base_price=39.99,
            currency="USD",
            weight_kg=0.45,
            stock_qty=8,
            safety_stock=30,
            target_platform="amazon",
            target_languages=["en", "ja"],
            status="imported",
            data_origin="simulated",
        ),
        ProductDraft(
            tenant_id=tenant.id,
            shop_id=eu_shop.id,
            sku="CB-FIT-004",
            source_title="智能计数无绳跳绳 双模式室内有氧健身器材",
            source_description="高清LED计数显示，无绳重力球与有绳双模式自由切换，静音轴承。",
            category="Sports & Fitness",
            brand="AeroFit",
            cost_amount=4.5,
            base_price=24.99,
            currency="EUR",
            weight_kg=0.35,
            stock_qty=95,
            safety_stock=25,
            target_platform="tiktok_shop",
            target_languages=["en", "de", "es"],
            status="imported",
            data_origin="simulated",
        ),
    ]
    db.add_all(products)
    db.flush()

    # Seed realistic simulated orders across past 7 days + today
    now = datetime.now(UTC)
    sample_orders = [
        ("CB-ORD-1001", "shopify", "Jason Miller", "US", "delivered", "USD", 89.99, 7.2, 8.5, 26.5, 0.0, "", 0, "CB-ELEC-001", "AeroBrew Portable Espresso Maker", 1, 89.99, 26.5),
        ("CB-ORD-1002", "shopify", "Emily Watson", "US", "delayed", "USD", 124.98, 9.8, 12.0, 34.3, 0.0, "carrier_transit_stalled_5d", 0, "CB-ELEC-001", "AeroBrew Portable Espresso Maker", 1, 89.99, 26.5),
        ("CB-ORD-1003", "amazon", "Mark Davis", "US", "refunded", "USD", 39.99, 6.0, 6.5, 9.2, 39.99, "defective_doa_claim", 0, "CB-OUT-003", "Solar Camping Lantern", 1, 39.99, 9.2),
        ("CB-ORD-1004", "shopify", "Chloe Brown", "US", "shipped", "USD", 179.98, 14.4, 11.2, 53.0, 0.0, "", 0, "CB-ELEC-001", "AeroBrew Portable Espresso Maker", 2, 89.99, 26.5),
        ("CB-ORD-1005", "amazon", "Daniel Kim", "US", "delivered", "USD", 69.98, 10.5, 9.0, 15.6, 0.0, "", 0, "CB-HOME-002", "Ergonomic Lumbar Support Pillow", 2, 34.99, 7.8),
        ("CB-ORD-1006", "shopify", "Hannah Lee", "US", "delivered", "USD", 89.99, 7.2, 8.5, 26.5, 0.0, "", 1, "CB-ELEC-001", "AeroBrew Portable Espresso Maker", 1, 89.99, 26.5),
        ("CB-ORD-1007", "amazon", "Lucas Garcia", "US", "delivered", "USD", 104.97, 15.7, 10.0, 23.4, 0.0, "", 2, "CB-HOME-002", "Ergonomic Lumbar Support Pillow", 3, 34.99, 7.8),
        ("CB-ORD-1008", "shopify", "Olivia Moore", "US", "delivered", "USD", 179.98, 14.4, 11.2, 53.0, 0.0, "", 3, "CB-ELEC-001", "AeroBrew Portable Espresso Maker", 2, 89.99, 26.5),
        ("CB-ORD-1009", "amazon", "Noah Taylor", "US", "delivered", "USD", 79.98, 12.0, 8.0, 18.4, 0.0, "", 4, "CB-OUT-003", "Solar Camping Lantern", 2, 39.99, 9.2),
        ("CB-ORD-1010", "shopify", "Sophia Clark", "US", "delivered", "USD", 89.99, 7.2, 8.5, 26.5, 0.0, "", 5, "CB-ELEC-001", "AeroBrew Portable Espresso Maker", 1, 89.99, 26.5),
        ("CB-ORD-1011", "shopify", "Liam White", "US", "delivered", "USD", 124.98, 10.0, 11.0, 34.3, 0.0, "", 6, "CB-ELEC-001", "AeroBrew Portable Espresso Maker", 1, 89.99, 26.5),
    ]
    for (
        ord_no, plat, cname, country, st, cur, gross, fee, ship, cogs, ref_amt, anom, days_ago, sku, ptitle, qty, uprice, ucost
    ) in sample_orders:
        o = Order(
            tenant_id=tenant.id,
            shop_id=us_shop.id,
            order_no=ord_no,
            platform=plat,
            customer_name=cname,
            customer_country=country,
            status=st,
            currency=cur,
            gross_amount=gross,
            platform_fee=fee,
            shipping_cost=ship,
            cogs_amount=cogs,
            refund_amount=ref_amt,
            anomaly_flag=anom,
            data_origin="simulated",
            ordered_at=now - timedelta(days=days_ago, hours=2),
        )
        db.add(o)
        db.flush()
        db.add(
            OrderItem(
                tenant_id=tenant.id,
                order_id=o.id,
                sku=sku,
                product_title=ptitle,
                quantity=qty,
                unit_price=uprice,
                unit_cost=ucost,
            )
        )
        if ord_no == "CB-ORD-1001":
            db.add(
                Shipment(
                    tenant_id=tenant.id,
                    order_id=o.id,
                    order_no=ord_no,
                    carrier="USPS Priority",
                    tracking_no="USPS940011189922001",
                    current_status="delivered",
                    estimated_delivery=(now - timedelta(days=1)).date().isoformat(),
                    events_json=[
                        {"time": (now - timedelta(days=6)).isoformat(), "location": "Shenzhen Hub", "detail": "Parcel picked up by carrier"},
                        {"time": (now - timedelta(days=2)).isoformat(), "location": "Los Angeles ISC", "detail": "Cleared US Customs"},
                        {"time": (now - timedelta(days=1)).isoformat(), "location": "Austin, TX", "detail": "Delivered to front porch"},
                    ],
                )
            )
        elif ord_no == "CB-ORD-1002":
            db.add(
                Shipment(
                    tenant_id=tenant.id,
                    order_id=o.id,
                    order_no=ord_no,
                    carrier="YunExpress US Direct",
                    tracking_no="YT26001122334455",
                    current_status="customs",
                    estimated_delivery=(now + timedelta(days=3)).date().isoformat(),
                    events_json=[
                        {"time": (now - timedelta(days=7)).isoformat(), "location": "Shenzhen Hub", "detail": "Departed origin facility"},
                        {"time": (now - timedelta(days=5)).isoformat(), "location": "Chicago O'Hare Gateway", "detail": "Awaiting customs inspection (stalled 5 days)"},
                    ],
                )
            )
        elif ord_no == "CB-ORD-1004":
            db.add(
                Shipment(
                    tenant_id=tenant.id,
                    order_id=o.id,
                    order_no=ord_no,
                    carrier="USPS Priority",
                    tracking_no="USPS940011189922004",
                    current_status="in_transit",
                    estimated_delivery=(now + timedelta(days=2)).date().isoformat(),
                    events_json=[
                        {"time": (now - timedelta(days=2)).isoformat(), "location": "Shenzhen Hub", "detail": "Departed origin sorting center"},
                        {"time": (now - timedelta(hours=10)).isoformat(), "location": "Los Angeles, CA", "detail": "In transit to destination facility"},
                    ],
                )
            )

    # Seed Knowledge Base + ingest enterprise policy documents
    kb = KnowledgeBase(
        tenant_id=tenant.id,
        shop_id=None,
        name="AeroBrew Enterprise SOP & Policies (Simulated)",
        category="general",
        description="Official return policy, global logistics SLA, product troubleshooting FAQ, and CS escalation rules.",
        embedding_model=settings.default_embedding_model,
    )
    db.add(kb)
    db.commit()
    db.refresh(kb)

    embed_override = override_embed_provider
    for doc_spec in KB_DOCS:
        try:
            await ingest_document(
                db,
                tenant_id=tenant.id,
                kb_id=kb.id,
                title=doc_spec["title"],
                filename=doc_spec["file_name"],
                file_bytes=doc_spec["content"].encode("utf-8"),
                doc_category=doc_spec["category"],
                language=doc_spec["language"],
                data_origin="simulated",
                override_embed_provider=embed_override,
            )
        except Exception:
            # If Ollama is temporarily offline on a cold machine without daemon, store document with lexical-compatible local fallback only when needed
            embed_override = "local_ngram"
            await ingest_document(
                db,
                tenant_id=tenant.id,
                kb_id=kb.id,
                title=doc_spec["title"],
                filename=doc_spec["file_name"],
                file_bytes=doc_spec["content"].encode("utf-8"),
                doc_category=doc_spec["category"],
                language=doc_spec["language"],
                data_origin="simulated",
                override_embed_provider="local_ngram",
            )

    # Seed one simulated customer session
    demo_sess = CustomerSession(
        tenant_id=tenant.id,
        shop_id=us_shop.id,
        customer_name="Emily Watson",
        customer_email="emily.w@example.com",
        channel="shopify_inbox",
        detected_language="en",
        order_no="CB-ORD-1002",
        status="open",
        data_origin="simulated",
    )
    db.add(demo_sess)
    db.flush()
    db.add(
        CustomerMessage(
            tenant_id=tenant.id,
            session_id=demo_sess.id,
            sender="customer",
            content="Hi, I ordered the espresso maker (CB-ORD-1002) a week ago. Why hasn't the tracking updated?",
            language="en",
            intent="logistics_tracking",
        )
    )
    db.commit()

    return {"tenant_id": tenant.id, "shop_id": us_shop.id}
