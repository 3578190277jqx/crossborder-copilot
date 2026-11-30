"""Tests for P3 hardening: webhook SSRF guard, report idempotency, dispatch retry,
and numeric consistency between the LLM narrative and the deterministic metrics.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.models.commerce import DailyReport
from app.models.tenant import Shop, Tenant
from app.services import report_service as svc
from app.services.report_consistency_service import audit_report_consistency
from app.services.webhook_service import validate_webhook_url


@pytest.fixture()
def seeded(db_session):
    from app.seed.bootstrap import ensure_seed_data

    asyncio.run(ensure_seed_data(db_session))
    tenant = db_session.scalar(select(Tenant))
    shop = db_session.scalar(select(Shop).where(Shop.tenant_id == tenant.id))
    return db_session, tenant, shop


METRICS = {
    "report_date": "2026-11-30",
    "order_count": 5,
    "gross_revenue": 504.92,
    "refund_amount": 39.99,
    "refund_rate_pct": 7.92,
    "net_revenue": 464.93,
    "cogs_amount": 106.0,
    "platform_fee": 50.49,
    "shipping_cost": 25.0,
    "gross_profit": 231.23,
    "gross_margin_pct": 49.73,
    "avg_order_value": 100.98,
    "data_origins": ["simulated"],
    "anomalies": [],
}


def _save(db, tenant, shop, *, webhook_url="", consistency=None, markdown="# report"):
    return svc.save_daily_report(
        db,
        tenant_id=tenant.id,
        shop_id=shop.id,
        report_date_str=METRICS["report_date"],
        base_currency="USD",
        metrics=METRICS,
        anomalies=[],
        inventory_alerts=[],
        ai_summary_markdown=markdown,
        consistency=consistency or {},
        webhook_url=webhook_url,
    )


# ------------------------------------------------------------------ SSRF guard


def test_webhook_rejects_http_when_not_allowed():
    ok, reason = validate_webhook_url("http://hooks.example.com/x")
    assert not ok
    assert "https" in reason


def test_webhook_rejects_loopback_and_metadata():
    for url in (
        "https://localhost/hook",
        "https://127.0.0.1/hook",
        "https://169.254.169.254/latest/meta-data/",
        "https://10.0.0.5/hook",
        "https://192.168.1.10/hook",
        "https://[::1]/hook",
    ):
        ok, _ = validate_webhook_url(url)
        assert not ok, url


def test_webhook_rejects_hostname_resolving_to_private(monkeypatch):
    monkeypatch.setattr(
        "app.services.webhook_service.socket.getaddrinfo",
        lambda *a, **k: [(2, 1, 6, "", ("10.1.2.3", 0))],
    )
    ok, reason = validate_webhook_url("https://internal.example.com/hook")
    assert not ok
    assert "内网" in reason


def test_webhook_accepts_public_https(monkeypatch):
    monkeypatch.setattr(
        "app.services.webhook_service.socket.getaddrinfo",
        lambda *a, **k: [(2, 1, 6, "", ("93.184.216.34", 0))],
    )
    ok, reason = validate_webhook_url("https://hooks.example.com/services/T000")
    assert ok, reason


# ------------------------------------------------------------------ idempotency


def test_same_day_report_is_upserted_not_duplicated(seeded):
    db, tenant, shop = seeded
    first = _save(db, tenant, shop)
    second = _save(db, tenant, shop, markdown="# regenerated")

    rows = db.scalars(
        select(DailyReport).where(
            DailyReport.tenant_id == tenant.id,
            DailyReport.shop_id == shop.id,
            DailyReport.report_date == date(2026, 11, 30),
        )
    ).all()
    assert len(rows) == 1, "a second run for the same day must not create a second report"
    assert first.id == second.id
    assert rows[0].ai_summary_markdown == "# regenerated"


def test_report_without_webhook_is_not_configured_and_not_retried(seeded):
    db, tenant, shop = seeded
    rec = _save(db, tenant, shop)

    channels = {c["channel"]: c for c in rec.delivery_channels}
    assert channels["in_app_report_center"]["status"] == "delivered"
    assert channels["external_webhook"]["status"] == "not_configured"
    assert rec.next_retry_at is None


# ------------------------------------------------------------------ dispatch retry


def test_failed_webhook_schedules_retry(seeded, monkeypatch):
    db, tenant, shop = seeded
    monkeypatch.setattr(
        svc, "post_webhook", lambda url, payload, timeout: {"ok": False, "status": "error", "error": "HTTP 500", "http_status": 500}
    )
    monkeypatch.setattr(svc, "validate_webhook_url", lambda url: (True, "ok"))

    rec = _save(db, tenant, shop, webhook_url="https://hooks.example.com/x")
    channels = {c["channel"]: c for c in rec.delivery_channels}

    assert channels["external_webhook"]["status"] == "failed"
    assert rec.dispatch_attempts == 1
    assert rec.next_retry_at is not None
    assert "HTTP 500" in rec.last_dispatch_error


def test_blocked_webhook_is_recorded_and_never_retried(seeded, monkeypatch):
    db, tenant, shop = seeded
    monkeypatch.setattr(
        svc,
        "post_webhook",
        lambda url, payload, timeout: {"ok": False, "status": "blocked", "error": "behind policy", "http_status": None},
    )
    monkeypatch.setattr(svc, "validate_webhook_url", lambda url: (True, "ok"))

    rec = _save(db, tenant, shop, webhook_url="https://hooks.example.com/x")
    channels = {c["channel"]: c for c in rec.delivery_channels}
    assert channels["external_webhook"]["status"] == "blocked"
    assert rec.next_retry_at is None


def test_successful_redispatch_clears_retry_state(seeded, monkeypatch):
    db, tenant, shop = seeded
    monkeypatch.setattr(svc, "validate_webhook_url", lambda url: (True, "ok"))
    monkeypatch.setattr(
        svc, "post_webhook", lambda url, payload, timeout: {"ok": False, "status": "error", "error": "timeout", "http_status": None}
    )
    rec = _save(db, tenant, shop, webhook_url="https://hooks.example.com/x")
    assert rec.next_retry_at is not None

    monkeypatch.setattr(
        svc, "post_webhook", lambda url, payload, timeout: {"ok": True, "status": "delivered", "error": "", "http_status": 200}
    )
    result = svc.redispatch_report(db, report=rec, actor_id="tester")

    assert result["delivery"]["status"] == "delivered"
    assert rec.next_retry_at is None
    assert rec.last_dispatch_error == ""


def test_retry_exhaustion_marks_abandoned(seeded, monkeypatch):
    db, tenant, shop = seeded
    monkeypatch.setattr(svc, "validate_webhook_url", lambda url: (True, "ok"))
    monkeypatch.setattr(
        svc, "post_webhook", lambda url, payload, timeout: {"ok": False, "status": "error", "error": "boom", "http_status": 502}
    )
    monkeypatch.setattr(get_settings(), "report_dispatch_max_attempts", 2)

    rec = _save(db, tenant, shop, webhook_url="https://hooks.example.com/x")
    second = svc.redispatch_report(db, report=rec, actor_id="scheduler")

    assert second["delivery"]["status"] == "abandoned"
    assert rec.next_retry_at is None


# ------------------------------------------------------------------ consistency


def test_consistency_flags_wrong_margin():
    audit = audit_report_consistency(
        {"executive_summary": "Gross margin reached 62% today, a strong improvement."},
        METRICS,
    )
    assert audit["status"] == "mismatch"
    assert audit["mismatch_count"] == 1
    assert audit["mismatches"][0]["field"] == "gross_margin_pct"
    assert audit["mismatches"][0]["expected"] == 49.73


def test_consistency_accepts_correct_numbers():
    audit = audit_report_consistency(
        {"executive_summary": "Revenue was $504.92 with a 49.73% gross margin across 5 orders."},
        METRICS,
    )
    assert audit["status"] == "consistent"
    assert audit["mismatch_count"] == 0


def test_consistency_reports_no_claims_when_narrative_has_no_numbers():
    audit = audit_report_consistency(
        {"executive_summary": "Business is stable.", "key_findings": ["No anomalies detected."]},
        METRICS,
    )
    assert audit["status"] == "no_claims"
    assert audit["checked_claims"] == 0


def test_consistency_handles_chinese_narrative():
    audit = audit_report_consistency(
        {"executive_summary": "今日毛利率 62%，表现强劲。", "key_findings": ["退款率 7.92% 属正常区间。"]},
        METRICS,
    )
    assert audit["status"] == "mismatch"
    fields = {m["field"] for m in audit["mismatches"]}
    assert "gross_margin_pct" in fields
    assert "refund_rate_pct" not in fields  # 7.92 matches


def test_number_in_another_sentence_is_not_treated_as_a_claim():
    # Regression: a ±N-char window used to drag "较前7天增长显著" into the "退款率略高" claim
    # and report 7.0 vs 7.92 as a fake mismatch.
    audit = audit_report_consistency(
        {
            "executive_summary": "部分订单出现延迟，需优化物流效率。",
            "key_findings": ["退款率略高，需加强产品品质控制。", "毛利率保持在49.73%，表现良好。"],
        },
        METRICS,
    )
    assert audit["status"] == "consistent", audit["mismatches"]
    fields = [c["field"] for c in audit["claims"]]
    assert "refund_rate_pct" not in fields
    assert "gross_margin_pct" in fields


def test_margin_keyword_does_not_leak_into_gross_profit():
    # "毛利" is a substring of "毛利率": without span de-duplication the margin percentage
    # gets compared against the gross-profit amount and reported as a false mismatch.
    audit = audit_report_consistency(
        {"executive_summary": "整体毛利率保持在49.73%，盈利能力良好。"},
        METRICS,
    )
    assert audit["status"] == "consistent", audit["mismatches"]
    assert [c["field"] for c in audit["claims"]] == ["gross_margin_pct"]


def test_net_sales_keyword_does_not_leak_into_gross_revenue():
    audit = audit_report_consistency(
        {"executive_summary": "净销售额 464.93 美元，销售额口径的 GMV 为 $504.92。"},
        METRICS,
    )
    assert audit["status"] == "consistent", audit["mismatches"]
    fields = {c["field"] for c in audit["claims"]}
    assert "net_revenue" in fields
    assert "gross_revenue" in fields
