"""Tests for the Workflow B closed loop: citation integrity + honest reply delivery.

Each test pins a defect from the P2 audit:
- approving a support ticket flipped the approval row but never delivered the draft;
- a low-risk draft was stored and then silently stranded (nothing ever sent it);
- no delivery state existed, so an unsent reply was indistinguishable from a sent one;
- citation tags emitted by the model were trusted without checking they were retrieved.
"""

import asyncio
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.core.security import CurrentUser
from app.models.support import CustomerMessage, CustomerSession, SupportTicket
from app.models.tenant import Shop, Tenant, User
from app.models.workflow import ApprovalTask, WorkflowNodeLog, WorkflowRun
from app.services.approval_service import decide_approval_task
from app.services.support_delivery_service import deliver_reply, latest_draft
from app.workflows.cs_workflow import _verify_citations


@pytest.fixture()
def seeded(db_session):
    from app.seed.bootstrap import ensure_seed_data

    asyncio.run(ensure_seed_data(db_session))
    tenant = db_session.scalar(select(Tenant))
    shop = db_session.scalar(select(Shop).where(Shop.tenant_id == tenant.id))
    user = db_session.scalar(select(User).where(User.tenant_id == tenant.id))
    return db_session, tenant, shop, user


def _session(db, tenant, shop, channel: str) -> CustomerSession:
    sess = CustomerSession(
        tenant_id=tenant.id,
        shop_id=shop.id,
        customer_name="Test Buyer",
        customer_email="buyer@example.com",
        channel=channel,
        detected_language="en",
        status="open",
        data_origin="simulated",
    )
    db.add(sess)
    db.commit()
    db.refresh(sess)
    return sess


def _draft(db, tenant, sess, run_id=None) -> CustomerMessage:
    msg = CustomerMessage(
        tenant_id=tenant.id,
        session_id=sess.id,
        sender="ai_draft",
        content="You may return unopened items within 30 days.",
        language="en",
        intent="after_sales_return",
        confidence=0.82,
        citations_json=[{"citation_tag": "[source:After-Sales#chunk-0]"}],
        requires_human_handoff=False,
        workflow_run_id=run_id,
        delivery_status="draft",
    )
    db.add(msg)
    db.commit()
    db.refresh(msg)
    return msg


# ---------------------------------------------------------------- citation integrity


def test_verify_citations_drops_invented_tags():
    hits = [{"citation_tag": "[source:After-Sales#chunk-0]"}]
    cited, unverified, mode, refs = _verify_citations(
        ["[source:After-Sales#chunk-0]", "[source:Secret Refund Policy#chunk-9]"], hits
    )
    assert [h["citation_tag"] for h in cited] == ["[source:After-Sales#chunk-0]"]
    assert unverified == ["[source:Secret Refund Policy#chunk-9]"]
    assert mode == "partially_unverified"
    assert refs == []


def test_verify_citations_keeps_uncited_hits_as_reference_only():
    hits = [
        {"citation_tag": "[source:A#chunk-0]"},
        {"citation_tag": "[source:B#chunk-1]"},
        {"citation_tag": "[source:C#chunk-2]"},
    ]
    cited, unverified, mode, refs = _verify_citations([], hits)
    assert mode == "reference_only"
    assert cited == []
    assert [h["citation_tag"] for h in refs] == ["[source:A#chunk-0]", "[source:B#chunk-1]"]
    assert unverified == []


def test_verify_citations_all_invented_never_promotes_unverified_hits():
    hits = [{"citation_tag": "[source:A#chunk-0]"}]
    cited, unverified, mode, refs = _verify_citations(["[source:Fake#chunk-1]"], hits)
    assert unverified == ["[source:Fake#chunk-1]"]
    assert cited == []
    assert [h["citation_tag"] for h in refs] == ["[source:A#chunk-0]"]
    assert mode == "unverified_only"


def test_verify_citations_without_hits():
    cited, unverified, mode, refs = _verify_citations([], [])
    assert cited == [] and unverified == [] and mode == "none" and refs == []


# ---------------------------------------------------------------- delivery honesty


def test_marketplace_channel_reports_not_configured(seeded):
    db, tenant, shop, user = seeded
    sess = _session(db, tenant, shop, "shopify_inbox")
    msg = _draft(db, tenant, sess)

    info = deliver_reply(db, tenant_id=tenant.id, message=msg, session=sess, actor_id=user.id)

    assert info["delivery_status"] == "not_configured"
    assert info["delivered_to_customer"] is False
    assert "shopify" in info["note"].lower()
    db.refresh(msg)
    db.refresh(sess)
    assert msg.delivered_at is None
    # The session must not claim the customer has been answered.
    assert sess.status == "pending_delivery"


def test_station_internal_channel_is_workbench_only(seeded):
    db, tenant, shop, user = seeded
    sess = _session(db, tenant, shop, "web_widget")
    msg = _draft(db, tenant, sess)

    info = deliver_reply(db, tenant_id=tenant.id, message=msg, session=sess, actor_id=user.id)

    assert info["delivery_status"] == "in_workbench_only"
    assert info["delivered_to_customer"] is False
    db.refresh(msg)
    assert msg.delivery_status == "in_workbench_only"


def test_unknown_channel_is_not_silently_treated_as_delivered(seeded):
    db, tenant, shop, user = seeded
    sess = _session(db, tenant, shop, "carrier_pigeon")
    msg = _draft(db, tenant, sess)

    info = deliver_reply(db, tenant_id=tenant.id, message=msg, session=sess, actor_id=user.id)

    assert info["delivery_status"] == "not_configured"
    assert "未知渠道" in info["note"]


def test_latest_draft_scoping(seeded):
    db, tenant, shop, user = seeded
    sess = _session(db, tenant, shop, "shopify_inbox")
    first = _draft(db, tenant, sess, run_id="run-a")
    second = _draft(db, tenant, sess, run_id="run-b")

    assert latest_draft(db, tenant_id=tenant.id, session_id=sess.id).id == second.id
    assert latest_draft(db, tenant_id=tenant.id, session_id=sess.id, workflow_run_id="run-a").id == first.id


# ---------------------------------------------------------------- approval closes the loop


def _approval_setup(db, tenant, shop, user, channel="shopify_inbox"):
    sess = _session(db, tenant, shop, channel)
    run = WorkflowRun(
        tenant_id=tenant.id,
        shop_id=shop.id,
        workflow_type="customer_service",
        status="waiting_approval",
        current_node="human_review_handoff",
        trigger_source="manual",
        created_by=user.id,
        input_payload={"session_id": sess.id},
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    msg = _draft(db, tenant, sess, run_id=run.id)
    ticket = SupportTicket(
        tenant_id=tenant.id,
        shop_id=shop.id,
        session_id=sess.id,
        ticket_type="human_handoff",
        priority="normal",
        summary="Intent=after_sales_return",
        suggested_action=msg.content,
        status="open",
    )
    db.add(ticket)
    db.commit()
    db.refresh(ticket)

    task = ApprovalTask(
        tenant_id=tenant.id,
        shop_id=shop.id,
        workflow_run_id=run.id,
        task_type="human_handoff",
        entity_type="support_ticket",
        entity_id=ticket.id,
        title="CS Review",
        risk_level="medium",
        summary="handoff",
        payload_json={"session_id": sess.id, "ai_draft_reply": msg.content},
        requested_by=user.id,
        status="pending",
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    return sess, run, msg, ticket, task


def test_approved_support_ticket_delivers_draft(seeded):
    db, tenant, shop, seed_user = seeded
    sess, run, msg, ticket, task = _approval_setup(db, tenant, shop, seed_user)
    reviewer = CurrentUser(
        user_id=seed_user.id,
        email=seed_user.email,
        full_name="Reviewer",
        role="admin",
        tenant_id=tenant.id,
        shop_ids=[shop.id],
    )

    decide_approval_task(db, user=reviewer, approval_id=task.id, decision="approved", comment="ok")

    db.refresh(msg)
    db.refresh(ticket)
    db.refresh(sess)
    db.refresh(task)

    # Approved no longer means "marked and forgotten": a delivery attempt is recorded.
    assert msg.delivery_status == "not_configured"
    assert msg.delivery_channel == "shopify_inbox"
    assert task.payload_json["post_approval_delivery"]["delivery_status"] == "not_configured"
    assert ticket.status == "approved"

    node = db.scalar(
        select(WorkflowNodeLog).where(
            WorkflowNodeLog.workflow_run_id == run.id,
            WorkflowNodeLog.node_name == "deliver_approved_reply",
        )
    )
    assert node is not None and node.step_order == 8
    db.refresh(run)
    assert run.output_payload["post_approval_delivery"]["delivered_to_customer"] is False


def test_rejected_support_ticket_reopens_session_for_human(seeded):
    db, tenant, shop, seed_user = seeded
    sess, run, msg, ticket, task = _approval_setup(db, tenant, shop, seed_user)
    assert sess.status == "open"
    sess.status = "escalated"
    db.commit()

    reviewer = CurrentUser(
        user_id=seed_user.id,
        email=seed_user.email,
        full_name="Reviewer",
        role="admin",
        tenant_id=tenant.id,
        shop_ids=[shop.id],
    )
    decide_approval_task(db, user=reviewer, approval_id=task.id, decision="rejected", comment="needs rewrite")

    db.refresh(sess)
    db.refresh(ticket)
    db.refresh(msg)
    assert sess.status == "open", "rejected draft must return to the human workbench"
    assert ticket.status == "closed"
    assert msg.delivery_status == "draft", "a rejected reply must not be marked delivered"
    db.refresh(run)
    assert "post_approval_delivery" not in (run.output_payload or {})
