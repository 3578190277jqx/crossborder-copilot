"""Unit & contract tests for Pluggable Skills Registry and deterministic Skills."""

import pytest

from app.skills.executor import skill_executor
from app.skills.registry import skills_registry


def test_all_13_skills_discovered(client, db_session):
    skills = skills_registry.list_skills(db_session)
    ids = {s.skill_id for s in skills}
    expected = {
        "product-title-generator",
        "product-description-generator",
        "multilingual-localization",
        "listing-compliance-check",
        "customer-intent-classifier",
        "knowledge-retrieval",
        "customer-reply-generator",
        "order-status-query",
        "logistics-tracking",
        "order-anomaly-detection",
        "profit-calculator",
        "inventory-alert",
        "daily-operation-report",
    }
    assert expected.issubset(ids)


@pytest.mark.asyncio
async def test_deterministic_skills_and_rbac_toggle(client, db_session):
    from sqlalchemy import select
    from app.models.tenant import Shop, Tenant

    tenant = db_session.scalar(select(Tenant).where(Tenant.slug == "demo-enterprise"))
    shop = db_session.scalar(select(Shop).where(Shop.tenant_id == tenant.id))

    # Run profit-calculator skill
    profit = await skill_executor.execute(
        db=db_session,
        tenant_id=tenant.id,
        skill_id="profit-calculator",
        input_payload={
            "gross_amount": 500.0,
            "refund_amount": 0.0,
            "cogs_amount": 150.0,
            "platform_fee": 50.0,
            "shipping_cost": 50.0,
            "currency": "USD",
            "target_currency": "USD",
        },
        agent_name="operation_agent",
        actor_permission="read",
    )
    assert profit["gross_profit"] == 250.0
    assert profit["gross_margin_pct"] == 50.0

    # Run inventory-alert skill
    inv = await skill_executor.execute(
        db=db_session,
        tenant_id=tenant.id,
        skill_id="inventory-alert",
        input_payload={"shop_id": shop.id},
        agent_name="operation_agent",
        actor_permission="read",
    )
    assert inv["alert_count"] >= 1
    assert any(a["sku"] == "CB-OUT-003" for a in inv["alerts"])

    # Agent whitelist enforcement: cs_agent cannot call profit-calculator
    with pytest.raises(PermissionError):
        await skill_executor.execute(
            db=db_session,
            tenant_id=tenant.id,
            skill_id="profit-calculator",
            input_payload={"gross_amount": 100},
            agent_name="cs_agent",
            actor_permission="read",
        )

    # Toggle disable & verify blocked
    skills_registry.set_enabled(db_session, "profit-calculator", False)
    with pytest.raises(PermissionError):
        await skill_executor.execute(
            db=db_session,
            tenant_id=tenant.id,
            skill_id="profit-calculator",
            input_payload={"gross_amount": 100},
            agent_name="operation_agent",
            actor_permission="read",
        )
    skills_registry.set_enabled(db_session, "profit-calculator", True)
