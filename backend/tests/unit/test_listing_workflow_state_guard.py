"""Regression test for a real Phase-1 defect found during takeover.

Before the fix, `run_product_listing_workflow` set `product.status = "processing"` on
entry and hardcoded `product.status = "imported"` in its failure branch. Consequence:
re-running the listing workflow on an already approved product, then failing (e.g. the
LLM provider is down), silently destroyed the approval state and pushed the product back
to `imported`. That is a compliance/audit problem, not a cosmetic one.
"""

import asyncio

import pytest
from sqlalchemy import select

from app.models.product import ProductDraft
from app.models.tenant import Tenant
from app.models.workflow import WorkflowRun
from app.workflows import listing_workflow as lw


@pytest.fixture()
def seeded_db(db_session):
    """db_session only creates tables; seed the demo tenant/product explicitly."""
    from app.seed.bootstrap import ensure_seed_data

    asyncio.run(ensure_seed_data(db_session))
    return db_session


def test_failed_rerun_does_not_downgrade_approved_product(seeded_db, monkeypatch):
    db = seeded_db
    tenant = db.scalar(select(Tenant))
    assert tenant is not None, "seed data must exist for this test"
    product = db.scalar(select(ProductDraft).where(ProductDraft.tenant_id == tenant.id))
    assert product is not None, "seed data must contain product drafts"

    # Simulate a product already approved by a reviewer.
    product.status = "approved"
    db.commit()

    async def boom(*args, **kwargs):
        raise RuntimeError("simulated node failure: LLM Gateway unavailable")

    monkeypatch.setattr(lw, "execute_workflow_node", boom)

    with pytest.raises(RuntimeError):
        asyncio.run(
            lw.run_product_listing_workflow(
                db,
                tenant_id=tenant.id,
                product_id=product.id,
                actor_id="tester",
                trigger_source="manual",
            )
        )

    db.expire_all()
    refreshed = db.get(ProductDraft, product.id)
    assert refreshed is not None
    assert refreshed.status == "approved", (
        f"failed rerun downgraded approval state to '{refreshed.status}'"
    )

    run = db.scalar(select(WorkflowRun).where(WorkflowRun.id == refreshed.latest_workflow_run_id))
    assert run is not None
    assert run.status == "failed"
    # The pre-run status must stay traceable for audit purposes.
    assert run.input_payload.get("previous_status") == "approved"
