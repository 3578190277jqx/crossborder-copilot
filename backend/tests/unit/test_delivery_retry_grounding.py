"""Tests for the two P2 hardening pieces:

1. Delivery retry queue: a blocked reply must be re-attempted with exponential backoff,
   capped, and abandoned explicitly - never silently forgotten and never reported sent.
2. Grounding audit: a real citation does not prove the claim attached to it. A reply that
   states "14 days" while the cited policy says "30 days" must be caught mechanically.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.models.support import CustomerMessage, CustomerSession
from app.models.tenant import Shop, Tenant
from app.services import support_delivery_service as svc
from app.services.grounding_service import assess_grounding, extract_facts
from app.services.support_delivery_service import (
    ABANDONED,
    NOT_CONFIGURED,
    _backoff_seconds,
    deliver_reply,
    delivery_queue,
    due_retries,
    process_due_retries,
)


@pytest.fixture()
def seeded(db_session):
    from app.seed.bootstrap import ensure_seed_data

    asyncio.run(ensure_seed_data(db_session))
    tenant = db_session.scalar(select(Tenant))
    shop = db_session.scalar(select(Shop).where(Shop.tenant_id == tenant.id))
    return db_session, tenant, shop


def _session(db, tenant, shop, channel="shopify_inbox") -> CustomerSession:
    sess = CustomerSession(
        tenant_id=tenant.id,
        shop_id=shop.id,
        customer_name="Retry Buyer",
        channel=channel,
        detected_language="en",
        status="open",
        data_origin="simulated",
    )
    db.add(sess)
    db.commit()
    db.refresh(sess)
    return sess


def _draft(db, tenant, sess, content="You may return unopened items within 30 days.") -> CustomerMessage:
    msg = CustomerMessage(
        tenant_id=tenant.id,
        session_id=sess.id,
        sender="ai_draft",
        content=content,
        language="en",
        intent="after_sales_return",
        confidence=0.8,
        requires_human_handoff=False,
        delivery_status="draft",
    )
    db.add(msg)
    db.commit()
    db.refresh(msg)
    return msg


# ------------------------------------------------------------------ backoff maths


def test_backoff_is_exponential_and_capped():
    settings = get_settings()
    base = settings.cs_delivery_retry_base_seconds
    cap = settings.cs_delivery_retry_max_seconds
    assert _backoff_seconds(1) == base
    assert _backoff_seconds(2) == base * 2
    assert _backoff_seconds(3) == base * 4
    assert _backoff_seconds(50) == cap


# ------------------------------------------------------------------ retry scheduling


def test_blocked_delivery_schedules_retry(seeded):
    db, tenant, shop = seeded
    sess = _session(db, tenant, shop)
    msg = _draft(db, tenant, sess)

    info = deliver_reply(db, tenant_id=tenant.id, message=msg, session=sess, actor_id="t")

    assert info["delivery_status"] == NOT_CONFIGURED
    assert info["delivered_to_customer"] is False
    assert msg.delivery_attempts == 1
    assert msg.next_retry_at is not None
    # SQLite drops timezone info on round-trip, so normalise before comparing.
    retry_at = msg.next_retry_at.replace(tzinfo=UTC) if msg.next_retry_at.tzinfo is None else msg.next_retry_at
    assert retry_at > datetime.now(UTC) - timedelta(seconds=5)
    assert "自动重试" in msg.delivery_note
    assert "NOT_CONFIGURED" in msg.last_delivery_error


def test_workbench_only_channel_is_not_retried(seeded):
    db, tenant, shop = seeded
    sess = _session(db, tenant, shop, channel="web_widget")
    msg = _draft(db, tenant, sess)

    info = deliver_reply(db, tenant_id=tenant.id, message=msg, session=sess, actor_id="t")

    assert info["delivery_status"] == "in_workbench_only"
    # Nothing external can ever transport this reply, so scheduling retries would be noise.
    assert msg.next_retry_at is None
    assert msg.delivery_attempts == 0


def test_retry_exhaustion_marks_abandoned(seeded, monkeypatch):
    db, tenant, shop = seeded
    sess = _session(db, tenant, shop)
    msg = _draft(db, tenant, sess)
    monkeypatch.setattr(get_settings(), "cs_delivery_max_attempts", 2)

    deliver_reply(db, tenant_id=tenant.id, message=msg, session=sess, actor_id="t")
    assert msg.delivery_status == NOT_CONFIGURED
    assert msg.delivery_attempts == 1

    # Pretend the retry time arrived.
    msg.next_retry_at = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()
    info = deliver_reply(db, tenant_id=tenant.id, message=msg, session=sess, actor_id="scheduler")

    assert info["delivery_status"] == ABANDONED
    assert info["abandoned"] is True
    assert msg.next_retry_at is None
    assert "abandoned" in msg.delivery_note


def test_successful_retry_clears_retry_state(seeded, monkeypatch):
    db, tenant, shop = seeded
    sess = _session(db, tenant, shop)
    msg = _draft(db, tenant, sess)
    deliver_reply(db, tenant_id=tenant.id, message=msg, session=sess, actor_id="t")
    assert msg.next_retry_at is not None

    class _Ok:
        provider_id = "shopify"
        required_credentials = ("SHOPIFY_SHOP_DOMAIN", "SHOPIFY_ACCESS_TOKEN")

        def send_customer_message(self, *, tenant_id, session_ref, text):
            return {"ok": True}

    monkeypatch.setattr(svc, "_adapter_for", lambda provider_id: _Ok())
    info = deliver_reply(db, tenant_id=tenant.id, message=msg, session=sess, actor_id="scheduler")

    assert info["delivery_status"] == "sent"
    assert info["delivered_to_customer"] is True
    assert msg.delivered_at is not None
    assert msg.next_retry_at is None
    assert msg.last_delivery_error == ""
    assert sess.status == "awaiting_customer"


# ------------------------------------------------------------------ queue draining


def test_due_retries_ignores_future_and_abandoned(seeded):
    db, tenant, shop = seeded
    sess = _session(db, tenant, shop)
    due_msg = _draft(db, tenant, sess)
    future_msg = _draft(db, tenant, sess)

    deliver_reply(db, tenant_id=tenant.id, message=due_msg, session=sess, actor_id="t")
    deliver_reply(db, tenant_id=tenant.id, message=future_msg, session=sess, actor_id="t")

    due_msg.next_retry_at = datetime.now(UTC) - timedelta(seconds=1)
    future_msg.next_retry_at = datetime.now(UTC) + timedelta(hours=1)
    db.commit()

    rows = due_retries(db, tenant_id=tenant.id)
    ids = {m.id for m in rows}
    assert due_msg.id in ids
    assert future_msg.id not in ids


def test_process_due_retries_counts_and_persists(seeded):
    db, tenant, shop = seeded
    sess = _session(db, tenant, shop)
    msg = _draft(db, tenant, sess)
    deliver_reply(db, tenant_id=tenant.id, message=msg, session=sess, actor_id="t")
    msg.next_retry_at = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()

    stats = process_due_retries(db, tenant_id=tenant.id, actor_id="scheduler")

    # The test DB is shared across this pytest session, so earlier cases may also leave
    # due rows behind. Assert on this reply specifically rather than on a global count.
    assert stats["due"] >= 1
    assert stats["still_blocked"] >= 1
    assert stats["sent"] == 0
    assert msg.delivery_attempts == 2  # one original + one retry


def test_delivery_queue_lists_only_blocked(seeded, monkeypatch):
    db, tenant, shop = seeded
    sess = _session(db, tenant, shop)
    blocked = _draft(db, tenant, sess)
    delivered = _draft(db, tenant, sess)

    deliver_reply(db, tenant_id=tenant.id, message=blocked, session=sess, actor_id="t")

    class _Ok:
        provider_id = "shopify"
        required_credentials = ("SHOPIFY_SHOP_DOMAIN",)

        def send_customer_message(self, *, tenant_id, session_ref, text):
            return {"ok": True}

    monkeypatch.setattr(svc, "_adapter_for", lambda provider_id: _Ok())
    deliver_reply(db, tenant_id=tenant.id, message=delivered, session=sess, actor_id="t")

    queue = delivery_queue(db, tenant_id=tenant.id)
    ids = {row["message_id"] for row in queue}
    assert blocked.id in ids
    assert delivered.id not in ids


# ------------------------------------------------------------------ grounding audit


def test_extract_facts_recognises_units_skus_and_money():
    facts = extract_facts("Returns within 30 days, 15% restocking, under $150, SKU CB-ELEC-001.")
    kinds = {k for k, _ in facts}
    assert "duration_day" in kinds
    assert "percent" in kinds
    assert "money" in kinds
    assert "sku" in kinds
    assert ("duration_day", "30") in facts


def test_grounding_flags_contradicted_fact():
    result = assess_grounding(
        "You may return unopened items within 14 days.",
        ["Unopened items may be returned within 30 days of delivery."],
    )
    assert result["checked_sentences"] == 1
    assert result["supported_sentences"] == 0
    assert result["grounding_score"] == 0.0
    assert result["unsupported_fact_count"] == 1
    assert result["unsupported_sentences"][0]["facts"] == ["duration_day:14"]


def test_grounding_accepts_supported_fact():
    result = assess_grounding(
        "You may return unopened items within 30 days.",
        ["Unopened items may be returned within 30 days of delivery."],
    )
    assert result["grounding_score"] == 1.0
    assert result["unsupported_fact_count"] == 0


def test_grounding_ignores_sentences_without_facts():
    result = assess_grounding(
        "Thanks for reaching out. We are sorry about the inconvenience.",
        ["Some policy text about returns."],
    )
    # Nothing verifiable was asserted: score is None, not 0.0.
    assert result["checked_sentences"] == 0
    assert result["grounding_score"] is None


def test_grounding_reports_partial_support():
    result = assess_grounding(
        "Returns are accepted within 30 days. A 15% restocking fee applies.",
        ["Returns are accepted within 30 days."],
    )
    assert result["checked_sentences"] == 2
    assert result["supported_sentences"] == 1
    assert result["grounding_score"] == 0.5
    assert result["unsupported_fact_count"] == 1


def test_grounding_matches_sku_from_cited_chunk():
    result = assess_grounding(
        "The CB-ELEC-001 unit supports 5V/2A charging.",
        ["Product CB-ELEC-001 specification sheet: 5V/2A adapter required."],
    )
    assert result["unsupported_fact_count"] == 0
    assert result["grounding_score"] == 1.0


def test_grounding_does_not_split_decimals_into_sentences():
    # "2.5 hours" must stay one sentence; splitting on the decimal used to turn the fact
    # into "5 hours" and produce a false positive.
    result = assess_grounding(
        "It takes 2.5 hours to fully charge.", ["Charging takes 2.5 hours from empty."]
    )
    assert result["checked_sentences"] == 1
    assert result["grounding_score"] == 1.0
    assert extract_facts("It takes 2.5 hours to charge.") == [("duration_hour", "2.5")]


def test_grounding_accepts_deterministic_tool_evidence():
    # Order numbers and ETAs come from the order/logistics tool, not from the KB: treating
    # them as unsupported would be a false positive.
    evidence = ['{"order_no": "CB-ORD-1002", "found": true, "status": "delayed_customs"}']
    result = assess_grounding(
        "Your order CB-ORD-1002 is delayed by customs.",
        ["Unrelated return policy text."],
        evidence_texts=evidence,
    )
    assert result["unsupported_fact_count"] == 0
    assert result["grounding_score"] == 1.0


def test_grounding_still_catches_fabrication_when_tool_evidence_present():
    evidence = ['{"order_no": "CB-ORD-1002", "found": true}']
    result = assess_grounding(
        "You may return items within 90 days.",
        ["Unopened items may be returned within 30 days."],
        evidence_texts=evidence,
    )
    assert result["unsupported_fact_count"] == 1
    assert result["unsupported_sentences"][0]["facts"] == ["duration_day:90"]
