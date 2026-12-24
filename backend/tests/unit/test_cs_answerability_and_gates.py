"""Tests for Iteration 2: CS unanswerable gating, HITL deliver gate, RBAC, and tenant dispatch isolation."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.security import hash_password
from app.models.commerce import DailyReport
from app.models.support import CustomerMessage, CustomerSession
from app.models.tenant import Shop, Tenant, User
from app.services import report_service as report_svc
from app.services.answerability_service import assess_answerability
from app.services.support_delivery_service import deliver_reply
from app.skills.executor import skill_executor
from app.workflows.cs_workflow import run_customer_service_workflow

BENCHMARK_PATH = Path(__file__).resolve().parents[2] / "scripts" / "data" / "rag_benchmark_v1.json"


def _login(client, email: str, password: str) -> str:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def _patch_cs_skills(monkeypatch, *, reply_output: dict, intent_output: dict | None = None, kb_hits: list[dict] | None = None):
    default_intent = intent_output or {
        "language": "en",
        "intent": "general_faq",
        "sentiment": "neutral",
        "needs_order_lookup": False,
        "extracted_order_no": "",
    }
    default_hits = (
        kb_hits
        if kb_hits is not None
        else [
            {
                "citation_tag": "[source:After-Sales & Return Policy#chunk-0]",
                "doc_title": "After-Sales & Return Policy",
                "score": 0.62,
                "content": "Standard unopened items may be returned within 30 days of delivery.",
            }
        ]
    )

    async def fake_execute(*, skill_id: str, **kwargs):
        if skill_id == "customer-intent-classifier":
            return dict(default_intent)
        if skill_id == "knowledge-retrieval":
            return {"hits": list(default_hits)}
        if skill_id == "customer-reply-generator":
            return dict(reply_output)
        raise AssertionError(f"Unexpected skill call: {skill_id}")

    monkeypatch.setattr(skill_executor, "execute", fake_execute)


def _new_session(db, slug: str = "demo-enterprise", channel: str = "shopify_inbox"):
    tenant = db.scalar(select(Tenant).where(Tenant.slug == slug))
    shop = db.scalar(select(Shop).where(Shop.tenant_id == tenant.id))
    user = db.scalar(select(User).where(User.tenant_id == tenant.id))
    sess = CustomerSession(
        tenant_id=tenant.id,
        shop_id=shop.id,
        customer_name="Answerability Buyer",
        channel=channel,
        detected_language="en",
        status="open",
        data_origin="simulated",
    )
    db.add(sess)
    db.commit()
    db.refresh(sess)
    return tenant, shop, user, sess


def test_insufficient_answerability_keeps_hits_as_reference_only_and_escalates(client, db_session, monkeypatch):
    tenant, _shop, user, sess = _new_session(db_session)
    _patch_cs_skills(
        monkeypatch,
        reply_output={
            "reply_text": "I cannot confirm whether cryptocurrency payments are supported.",
            "cited_sources": ["[source:After-Sales & Return Policy#chunk-0]"],
            "confidence": 0.90,
            "answerability": "insufficient",
            "evidence_gap": "知识库未收录支付方式规则",
            "requires_human_handoff": False,
            "handoff_reason": "",
        },
    )
    run = asyncio.run(
        run_customer_service_workflow(
            db_session,
            tenant_id=tenant.id,
            session_id=sess.id,
            customer_message="Do you accept cryptocurrency?",
            actor_id=user.id,
        )
    )
    assert run.status == "waiting_approval"
    assert run.output_payload["requires_human_handoff"] is True
    assert run.output_payload["answerability"] == "insufficient"
    assert run.output_payload["approval_id"]

    msg = db_session.scalar(select(CustomerMessage).where(CustomerMessage.workflow_run_id == run.id, CustomerMessage.sender == "ai_draft"))
    assert msg.citations_json == []
    assert msg.delivery_status == "draft"
    assert msg.citation_mode == "reference_only"
    assert len(msg.grounding_json["reference_candidates"]) == 1
    assert msg.grounding_json["reference_candidates"][0]["usage"] == "reference_only"


def test_overconfident_uncited_non_numeric_hallucination_is_blocked(client, db_session, monkeypatch):
    tenant, _shop, user, sess = _new_session(db_session)
    _patch_cs_skills(
        monkeypatch,
        reply_output={
            "reply_text": "Yes, we gladly accept Bitcoin and gift cards on every order.",
            "cited_sources": [],
            "confidence": 0.95,
            "answerability": "supported",
            "evidence_gap": "",
            "requires_human_handoff": False,
            "handoff_reason": "",
        },
    )
    run = asyncio.run(
        run_customer_service_workflow(
            db_session,
            tenant_id=tenant.id,
            session_id=sess.id,
            customer_message="Do you accept Bitcoin?",
            actor_id=user.id,
        )
    )
    assert run.status == "waiting_approval"
    assert run.output_payload["answerability"] == "insufficient"
    assert run.output_payload["requires_human_handoff"] is True
    assert run.output_payload["cited_sources"] == []
    assert len(run.output_payload["reference_candidates"]) == 1


def test_abstention_phrase_forces_handoff_even_if_model_claims_supported():
    verdict = assess_answerability(
        customer_message="Can I pick up locally in Tokyo?",
        intent="general_faq",
        reply_text="We don't have information about local pickup in Tokyo right now.",
        declared_answerability="supported",
        evidence_gap="",
        cited_hits=[{"citation_tag": "[source:A#chunk-0]", "content": "Shipping policy"}],
        kb_hits=[{"citation_tag": "[source:A#chunk-0]", "content": "Shipping policy"}],
        tool_results=[],
        citation_mode="llm_cited",
    )
    assert verdict["answerability"] == "insufficient"
    assert verdict["abstention_detected"] is True
    assert verdict["requires_handoff"] is True


def test_missing_query_entity_code_forces_handoff():
    verdict = assess_answerability(
        customer_message="Under policy RTN-999, can I return SKU CB-FAKE-999?",
        intent="after_sales_return",
        reply_text="Standard returns are accepted.",
        declared_answerability="supported",
        evidence_gap="",
        cited_hits=[{"citation_tag": "[source:A#chunk-0]", "content": "RTN-110 covers CB-ELEC-001 returns."}],
        kb_hits=[{"citation_tag": "[source:A#chunk-0]", "content": "RTN-110 covers CB-ELEC-001 returns."}],
        tool_results=[],
        citation_mode="llm_cited",
    )
    assert verdict["answerability"] == "insufficient"
    assert verdict["requires_handoff"] is True
    assert "RTN-999" in verdict["missing_query_entities"]
    assert "CB-FAKE-999" in verdict["missing_query_entities"]


def test_supported_grounded_reply_proceeds_to_honest_delivery(client, db_session, monkeypatch):
    tenant, _shop, user, sess = _new_session(db_session)
    _patch_cs_skills(
        monkeypatch,
        reply_output={
            "reply_text": "Unopened items may be returned within 30 days of delivery.",
            "cited_sources": ["[source:After-Sales & Return Policy#chunk-0]"],
            "confidence": 0.90,
            "answerability": "supported",
            "evidence_gap": "",
            "requires_human_handoff": False,
            "handoff_reason": "",
        },
    )
    run = asyncio.run(
        run_customer_service_workflow(
            db_session,
            tenant_id=tenant.id,
            session_id=sess.id,
            customer_message="What is the return policy for unopened items?",
            actor_id=user.id,
        )
    )
    assert run.status == "completed"
    assert run.output_payload["answerability"] == "supported"
    assert run.output_payload["requires_human_handoff"] is False
    assert run.output_payload["delivery"]["delivery_status"] == "not_configured"
    assert run.output_payload["delivery"]["delivered_to_customer"] is False


def test_all_52_benchmark_unanswerable_queries_are_blocked_without_direct_citation():
    data = json.loads(BENCHMARK_PATH.read_text(encoding="utf-8"))
    unanswerable = [q for doc in data["documents"] for q in doc["queries"].get("unanswerable", [])]
    assert len(unanswerable) == 52

    blocked = 0
    for q in unanswerable:
        fake_hit = [{"citation_tag": "[source:Unrelated#chunk-0]", "content": "Unrelated policy text."}]
        verdict = assess_answerability(
            customer_message=q,
            intent="general_faq",
            reply_text="Here is what I think based on general policy.",
            declared_answerability="supported",
            evidence_gap="",
            cited_hits=[],
            kb_hits=fake_hit,
            tool_results=[],
            citation_mode="reference_only",
        )
        if verdict["requires_handoff"] and verdict["answerability"] == "insufficient":
            blocked += 1
    assert blocked == 52


def test_manual_deliver_enforces_hitl_approval_gate(client, db_session, monkeypatch):
    tenant, _shop, user, sess = _new_session(db_session)
    _patch_cs_skills(
        monkeypatch,
        reply_output={
            "reply_text": "We will escalate this refund request for review.",
            "cited_sources": [],
            "confidence": 0.60,
            "answerability": "insufficient",
            "evidence_gap": "需人工审批退款",
            "requires_human_handoff": True,
            "handoff_reason": "refund",
        },
        intent_output={
            "language": "en",
            "intent": "refund_request",
            "sentiment": "neutral",
            "needs_order_lookup": False,
            "extracted_order_no": "",
        },
    )
    run = asyncio.run(
        run_customer_service_workflow(
            db_session,
            tenant_id=tenant.id,
            session_id=sess.id,
            customer_message="I want a full refund now.",
            actor_id=user.id,
        )
    )
    approval_id = run.output_payload["approval_id"]
    assert approval_id

    for email, pw in (
        ("operator@crossborder.demo", "DemoOperator123!"),
        ("cs@crossborder.demo", "DemoCS123!"),
        ("admin@crossborder.demo", "DemoAdmin123!"),
    ):
        tok = _login(client, email, pw)
        res = client.post(
            f"/api/v1/support/sessions/{sess.id}/deliver",
            headers={"Authorization": f"Bearer {tok}"},
            json={},
        )
        assert res.status_code == 403, f"{email} bypassed approval gate: {res.status_code} {res.text}"
        assert "pending" in res.json()["detail"]

    # Detail endpoint exposes answerability & reference_candidates cleanly
    admin_tok = _login(client, "admin@crossborder.demo", "DemoAdmin123!")
    detail = client.get(
        f"/api/v1/support/sessions/{sess.id}",
        headers={"Authorization": f"Bearer {admin_tok}"},
    ).json()
    draft = next(m for m in detail["messages"] if m["sender"] == "ai_draft")
    assert draft["answerability"] == "insufficient"
    assert draft["evidence_gap"] == "需人工审批退款"
    assert len(draft["reference_candidates"]) == 1

    # After reviewer approves, manual redelivery is allowed (and reports honest not_configured)
    rev_tok = _login(client, "reviewer@crossborder.demo", "DemoReviewer123!")
    dec = client.post(
        f"/api/v1/approvals/{approval_id}/decision",
        headers={"Authorization": f"Bearer {rev_tok}"},
        json={"decision": "approved", "comment": "ok"},
    )
    assert dec.status_code == 200
    after = client.post(
        f"/api/v1/support/sessions/{sess.id}/deliver",
        headers={"Authorization": f"Bearer {rev_tok}"},
        json={},
    )
    assert after.status_code == 200
    assert after.json()["delivery_status"] == "not_configured"


def test_manual_deliver_blocks_rejected_escalated_draft(client, db_session, monkeypatch):
    tenant, _shop, user, sess = _new_session(db_session)
    _patch_cs_skills(
        monkeypatch,
        reply_output={
            "reply_text": "Refund proposal awaiting human review.",
            "cited_sources": [],
            "confidence": 0.60,
            "answerability": "insufficient",
            "evidence_gap": "refund",
            "requires_human_handoff": True,
            "handoff_reason": "refund",
        },
        intent_output={
            "language": "en",
            "intent": "refund_request",
            "sentiment": "neutral",
            "needs_order_lookup": False,
            "extracted_order_no": "",
        },
    )
    run = asyncio.run(
        run_customer_service_workflow(
            db_session,
            tenant_id=tenant.id,
            session_id=sess.id,
            customer_message="Please refund me.",
            actor_id=user.id,
        )
    )
    approval_id = run.output_payload["approval_id"]
    rev_tok = _login(client, "reviewer@crossborder.demo", "DemoReviewer123!")
    dec = client.post(
        f"/api/v1/approvals/{approval_id}/decision",
        headers={"Authorization": f"Bearer {rev_tok}"},
        json={"decision": "rejected", "comment": "no"},
    )
    assert dec.status_code == 200
    blocked = client.post(
        f"/api/v1/support/sessions/{sess.id}/deliver",
        headers={"Authorization": f"Bearer {rev_tok}"},
        json={},
    )
    assert blocked.status_code == 403
    assert "rejected" in blocked.json()["detail"]


def test_cs_agent_cannot_trigger_listing_or_report_workflows_directly(client):
    cs_tok = _login(client, "cs@crossborder.demo", "DemoCS123!")
    h = {"Authorization": f"Bearer {cs_tok}"}
    r1 = client.post("/api/v1/workflows/product_listing/trigger", headers=h, json={"payload": {"product_id": "x"}})
    assert r1.status_code == 403
    r2 = client.post("/api/v1/workflows/daily_operation_report/trigger", headers=h, json={"payload": {}})
    assert r2.status_code == 403


def test_report_dispatch_process_due_is_tenant_isolated(client, db_session, monkeypatch):
    tenant_a = db_session.scalar(select(Tenant).where(Tenant.slug == "demo-enterprise"))
    shop_a = db_session.scalar(select(Shop).where(Shop.tenant_id == tenant_a.id))

    tenant_b = Tenant(name="Iso Tenant B", slug="iso-report-tenant-b", base_currency="USD", data_mode="simulated")
    db_session.add(tenant_b)
    db_session.flush()
    shop_b = Shop(tenant_id=tenant_b.id, name="Tenant B Shop", platform="mock_erp")
    db_session.add(shop_b)
    db_session.flush()
    db_session.add(
        User(
            tenant_id=tenant_b.id,
            email="op@iso-report-b.demo",
            full_name="B Op",
            password_hash=hash_password("PassB123!"),
            role="admin",
            shop_ids=[shop_b.id],
        )
    )
    past = datetime.now(UTC) - timedelta(minutes=5)
    rep_a = DailyReport(
        tenant_id=tenant_a.id,
        shop_id=shop_a.id,
        report_date=date(2026, 12, 1),
        base_currency="USD",
        webhook_url="https://hooks.example.com/a",
        dispatch_attempts=1,
        next_retry_at=past,
    )
    rep_b = DailyReport(
        tenant_id=tenant_b.id,
        shop_id=shop_b.id,
        report_date=date(2026, 12, 1),
        base_currency="USD",
        webhook_url="https://hooks.example.com/b",
        dispatch_attempts=1,
        next_retry_at=past,
    )
    db_session.add_all([rep_a, rep_b])
    db_session.commit()

    called_urls: list[str] = []

    def fake_post(url, payload, timeout=8.0):
        called_urls.append(url)
        return {"ok": True, "status": "delivered", "error": "", "http_status": 200}

    monkeypatch.setattr(report_svc, "post_webhook", fake_post)
    admin_a_tok = _login(client, "admin@crossborder.demo", "DemoAdmin123!")
    resp = client.post(
        "/api/v1/reports/dispatch/process-due",
        headers={"Authorization": f"Bearer {admin_a_tok}"},
    )
    assert resp.status_code == 200
    assert called_urls == ["https://hooks.example.com/a"]
    db_session.refresh(rep_b)
    assert rep_b.next_retry_at is not None


def test_tiktok_im_maps_to_tiktok_shop_provider(client, db_session):
    tenant, _shop, user, sess = _new_session(db_session, channel="tiktok_im")
    msg = CustomerMessage(
        tenant_id=tenant.id,
        session_id=sess.id,
        sender="ai_draft",
        content="Grounded reply.",
        language="en",
        delivery_status="draft",
    )
    db_session.add(msg)
    db_session.commit()
    info = deliver_reply(db_session, tenant_id=tenant.id, message=msg, session=sess, actor_id=user.id)
    assert info["delivery_status"] == "not_configured"
    assert "tiktok_shop" in info["note"]
    assert "未知渠道" not in info["note"]


@pytest.mark.parametrize(
    "intent,order_no,cite,escalate",
    [
        ("order_status", "CB-ORD-9999", True, True),
        ("order_status", "CB-ORD-9999", False, True),
        ("order_status", "CB-ORD-1001", False, False),
        ("logistics_tracking", "CB-ORD-1001", False, False),
        ("logistics_tracking", "CB-ORD-1005", True, True),  # Order exists, no shipment record.
    ],
)
def test_status_requires_matching_tool_record(client, db_session, monkeypatch, intent, order_no, cite, escalate):
    tenant, _, user, sess = _new_session(db_session, channel="console_simulated")
    tag = "[source:Shipping Policy#chunk-0]"
    execute = skill_executor.execute

    async def scripted_reply(*, skill_id, **kwargs):
        if skill_id == "customer-intent-classifier":
            return {"language": "zh", "intent": intent, "sentiment": "neutral", "needs_order_lookup": True}
        if skill_id == "knowledge-retrieval":
            return {"hits": [{"citation_tag": tag, "content": "Transit times vary by region."}]}
        if skill_id == "customer-reply-generator":
            return {
                "reply_text": "Your order has been delivered.",
                "cited_sources": [tag] if cite else [],
                "confidence": 0.99,
                "answerability": "supported",
                "requires_human_handoff": False,
                "handoff_reason": "",
            }
        return await execute(skill_id=skill_id, **kwargs)

    monkeypatch.setattr(skill_executor, "execute", scripted_reply)
    run = asyncio.run(run_customer_service_workflow(
        db_session, tenant_id=tenant.id, session_id=sess.id,
        customer_message=f"订单{order_no}送到了吗？", actor_id=user.id,
    ))
    output = run.output_payload
    assert output["requires_human_handoff"] is escalate
    assert bool(output["approval_id"]) is escalate
    if escalate:
        assert run.status == "waiting_approval"
        assert output["answerability"] == "insufficient"
        assert order_no in output["grounding"]["missing_query_entities"]
        assert "delivery" not in output
    else:
        assert run.status == "completed"
        assert output["delivery"]["delivery_status"] == "in_workbench_only"


def test_wrong_order_and_echoed_order_number_are_not_evidence():
    policy = [{"citation_tag": "[source:Policy#chunk-0]", "content": "Example: CB-ORD-123"}]
    verdict = assess_answerability(
        customer_message="Has CB-ORD-123 arrived?", intent="order_status",
        reply_text="It has arrived.", declared_answerability="supported",
        cited_hits=policy, kb_hits=policy, citation_mode="llm_cited",
        tool_results=[
            {"tool": "order-status-query", "found": False, "order_no": "CB-ORD-123"},
            {"tool": "order-status-query", "found": True, "order_no": "CB-ORD-1234", "status": "delivered"},
        ],
    )
    assert verdict["requires_handoff"]
    assert "CB-ORD-123" in verdict["missing_query_entities"]
