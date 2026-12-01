"""End-to-end verification for Workflow C (daily operation report).

Checks the invariants that the UI cannot fake:
  C1  a report with no webhook is stored in-app and marked not_configured (never "sent")
  C2  re-running the same day updates the existing report instead of creating a duplicate
  C3  the numeric-consistency audit is present and reflected in the markdown
  C4  an http:// or private-network webhook URL is rejected with 400 before any request
  C5  re-dispatching a report that has no webhook fails with 400 (no fake success)

Usage:
    ./.venv/Scripts/python.exe scripts/report_e2e.py
"""

from __future__ import annotations

import os
import sys

import httpx

BASE = os.getenv("CROSSBORDER_ACCEPTANCE_API_URL", "http://127.0.0.1:8000").rstrip("/") + "/api/v1"


def login(email: str, password: str) -> str:
    r = httpx.post(f"{BASE}/auth/login", json={"email": email, "password": password}, timeout=30)
    r.raise_for_status()
    return r.json()["access_token"]


def main() -> int:
    token = login("admin@crossborder.demo", "DemoAdmin123!")
    h = {"Authorization": f"Bearer {token}"}
    failures: list[str] = []

    print("=" * 78)
    print("C1/C3 — generate a report without webhook")
    r = httpx.post(f"{BASE}/reports/generate", headers=h, json={"base_currency": "USD"}, timeout=240)
    r.raise_for_status()
    out = r.json()
    payload = out.get("output") or {}
    report_id = payload.get("report_id")
    report_date = payload.get("report_date")
    channels = {c.get("channel"): c for c in (payload.get("delivery_channels") or [])}
    consistency = payload.get("consistency") or {}
    print(f"  run={out['workflow_run_id']} status={out['status']} report_id={report_id} date={report_date}")
    print(f"  channels: {[(k, v.get('status')) for k, v in channels.items()]}")
    print(f"  consistency: {consistency}")

    if out["status"] != "completed":
        failures.append(f"C1 run status {out['status']} != completed")
    if not report_id:
        failures.append("C1 workflow produced no report_id")
    if channels.get("in_app_report_center", {}).get("status") != "delivered":
        failures.append("C1 in-app channel not delivered")
    if channels.get("external_webhook", {}).get("status") != "not_configured":
        failures.append("C1 external webhook must be not_configured when unset (never faked as sent)")
    if consistency.get("status") not in ("consistent", "mismatch", "no_claims"):
        failures.append(f"C3 consistency status unexpected: {consistency.get('status')}")

    if report_id:
        d = httpx.get(f"{BASE}/reports/{report_id}", headers=h, timeout=30)
        d.raise_for_status()
        detail = d.json()
        md = detail["ai_summary_markdown"]
        print(f"  markdown length={len(md)}  consistency_json={detail['consistency'].get('status')}")
        print(f"  markdown head: {md.splitlines()[0][:70]}")
        if detail["consistency"].get("status") != consistency.get("status"):
            failures.append("C3 stored consistency differs from workflow output")
        if "一致性" not in md and "确定性" not in md:
            failures.append("C3 markdown does not carry the consistency section")
        if detail.get("next_retry_at"):
            failures.append("C1 unconfigured report should not be scheduled for retry")

        print()
        print("C2 — re-generate the same day (idempotency)")
        r2 = httpx.post(f"{BASE}/reports/generate", headers=h, json={"base_currency": "USD"}, timeout=240)
        r2.raise_for_status()
        again = (r2.json().get("output") or {}).get("report_id")
        print(f"  second run report_id={again} (same as first: {again == report_id})")
        if again != report_id:
            failures.append("C2 same-day re-run created a new report instead of updating")

        lst = httpx.get(f"{BASE}/reports", headers=h, timeout=30).json()
        same_day = [x for x in lst if x["report_date"] == report_date]
        print(f"  reports for {report_date}: {len(same_day)}")
        if len(same_day) != 1:
            failures.append(f"C2 expected 1 report for {report_date}, found {len(same_day)}")

        print()
        print("C5 — re-dispatch without a configured webhook")
        r3 = httpx.post(f"{BASE}/reports/{report_id}/dispatch", headers=h, timeout=60)
        print(f"  status={r3.status_code} detail={(r3.json().get('detail') or '')[:80]}")
        if r3.status_code != 400:
            failures.append(f"C5 expected 400 for report without webhook, got {r3.status_code}")

    print()
    print("=" * 78)
    print("C4 — SSRF guard on generate")
    for url in ("http://127.0.0.1:9999/hook", "https://169.254.169.254/latest/meta-data/", "https://10.0.0.5/x"):
        r4 = httpx.post(
            f"{BASE}/reports/generate", headers=h, json={"base_currency": "USD", "webhook_url": url}, timeout=60
        )
        detail = (r4.json().get("detail") or "")[:90] if r4.status_code == 400 else ""
        print(f"  {url:48} -> {r4.status_code} {detail}")
        if r4.status_code != 400:
            failures.append(f"C4 expected 400 for blocked webhook {url}, got {r4.status_code}")

    print()
    print("=" * 78)
    if failures:
        print(f"FAILED ({len(failures)}):")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
