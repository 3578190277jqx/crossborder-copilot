"""Integration test: approving a product-listing task must close the loop by
producing the export package (HITL half-loop defect found during takeover).

Before the fix, `decide_approval_task` only flipped `workflow_runs.status` to
`completed`; no listing package was produced and the operator had to export manually.
That contradicted docs/WORKFLOW_DESIGN.md §2 and made the approval gate cosmetic.
"""

import asyncio

import pytest
from sqlalchemy import select

from app.core.security import CurrentUser
from app.models.product import ListingExport, ProductDraft
from app.models.tenant import Tenant, User
from app.models.workflow import ApprovalTask, WorkflowNodeLog, WorkflowRun
from app.services.approval_service import create_approval_task, decide_approval_task


@pytest.fixture()
def seeded_db(db_session):
    from app.seed.bootstrap import ensure_seed_data

    asyncio.run(ensure_seed_data(db_session))
    return db_session


def _admin(db) -> CurrentUser:
    tenant = db.scalar(select(Tenant))
    user = db.scalar(select(User).where(User.tenant_id == tenant.id))
    return CurrentUser(
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        role="admin",
        tenant_id=tenant.id,
        shop_ids=[],
    )


def test_approving_listing_task_produces_export_package(seeded_db):
    db = seeded_db
    admin = _admin(db)
    product = db.scalar(select(ProductDraft).where(ProductDraft.tenant_id == admin.tenant_id))

    # A product sitting at the approval gate.
    product.status = "approved"
    run = WorkflowRun(
        tenant_id=admin.tenant_id,
        shop_id=product.shop_id,
        workflow_type="product_listing",
        status="waiting_approval",
        current_node="human_approval_gate",
        input_payload={"product_id": product.id},
        state_snapshot={},
        output_payload={},
        created_by=admin.user_id,
    )
    db.add(run)
    db.commit()

    task = create_approval_task(
        db,
        tenant_id=admin.tenant_id,
        shop_id=product.shop_id,
        workflow_run_id=run.id,
        task_type="product_listing_publish",
        entity_type="product_draft",
        entity_id=product.id,
        title=f"上架审批 {product.sku}",
        risk_level="low",
        summary="test fixture",
        payload_json={},
        requested_by=admin.user_id,
    )

    decided = decide_approval_task(
        db, user=admin, approval_id=task.id, decision="approved", comment="ok"
    )

    # 1) approval recorded
    assert decided.status == "approved"

    # 2) product really reached exported state
    db.expire_all()
    refreshed = db.get(ProductDraft, product.id)
    assert refreshed.status == "exported"

    # 3) an export package record exists and points at a real file on disk
    from pathlib import Path

    export = db.scalar(
        select(ListingExport)
        .where(ListingExport.product_id == product.id)
        .order_by(ListingExport.created_at.desc())
    )
    assert export is not None
    assert export.delivery_status == "exported_file_only"
    assert Path(export.file_path).exists(), f"export file missing: {export.file_path}"

    # 4) the post-approval step is auditable as workflow node #7
    node = db.scalar(
        select(WorkflowNodeLog).where(
            WorkflowNodeLog.workflow_run_id == run.id,
            WorkflowNodeLog.node_name == "export_listing_package",
        )
    )
    assert node is not None
    assert node.step_order == 7
    assert node.status == "completed"

    # 5) the workflow run carries the export outcome
    db.expire_all()
    refreshed_run = db.get(WorkflowRun, run.id)
    assert refreshed_run.output_payload["post_approval_export"]["status"] == "exported"
    assert refreshed_run.output_payload["post_approval_export"]["export_id"] == export.id


def test_rejecting_listing_task_never_exports(seeded_db):
    db = seeded_db
    admin = _admin(db)
    product = db.scalar(select(ProductDraft).where(ProductDraft.tenant_id == admin.tenant_id))
    product.status = "waiting_approval"
    db.commit()

    task = create_approval_task(
        db,
        tenant_id=admin.tenant_id,
        shop_id=product.shop_id,
        workflow_run_id=None,
        task_type="product_listing_publish",
        entity_type="product_draft",
        entity_id=product.id,
        title=f"上架审批 {product.sku}",
        risk_level="low",
        summary="test fixture",
        payload_json={},
        requested_by=admin.user_id,
    )

    decide_approval_task(db, user=admin, approval_id=task.id, decision="rejected", comment="no")

    db.expire_all()
    refreshed = db.get(ProductDraft, product.id)
    assert refreshed.status == "rejected"
    assert "post_approval_export" not in (db.get(ApprovalTask, task.id).payload_json or {})
