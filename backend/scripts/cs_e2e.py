"""End-to-end verification for Workflow B (smart customer service) closed loop.

Run against a live backend on :8000. Verifies both paths:
  A. low-risk policy question -> auto delivery attempt -> honest delivery_status
  B. refund request -> escalation + approval -> approve -> delivery recorded

Usage:
    ./.venv/Scripts/python.exe scripts/cs_e2e.py
"""

from __future__ import annotations

import json
import os
import sys

import httpx

BASE = os.getenv("CROSSBORDER_ACCEPTANCE_API_URL", "http://127.0.0.1:8000").rstrip("/") + "/api/v1"


def login(email: str, password: str) -> str:
    r = httpx.post(f"{BASE}/auth/login", json={"email": email, "password": password}, timeout=30)
    r.raise_for_status()
    return r.json()["access_token"]


def hdr(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def new_session(token: str, channel: str) -> str:
    r = httpx.post(
        f"{BASE}/support/sessions",
        headers=hdr(token),
        json={"customer_name": "E2E Buyer", "channel": channel},
        timeout=30,
    )
    r.raise_for_status()
    return r.json()["id"]


def send_message(token: str, session_id: str, text: str) -> dict:
    r = httpx.post(
        f"{BASE}/support/sessions/{session_id}/messages",
        headers=hdr(token),
        json={"message": text},
        timeout=180,
    )
    r.raise_for_status()
    return r.json()


def detail(token: str, session_id: str) -> dict:
    r = httpx.get(f"{BASE}/support/sessions/{session_id}", headers=hdr(token), timeout=30)
    r.raise_for_status()
    return r.json()


def show_messages(d: dict) -> None:
    for m in d["messages"]:
        cites = ", ".join(
            c.get("citation_tag", "?") for c in (m.get("citations") or [])[:2]
        ) or "-"
        print(
            f"    [{m['sender']:10}] delivery={m.get('delivery_status','?'):18} "
            f"cite_mode={m.get('citation_mode') or '-':22} conf={m.get('confidence')}"
        )
        print(f"       text: {(m['content'] or '')[:100].replace(chr(10), ' ')}")
        print(f"       cites: {cites}")
        if m.get("unverified_citations"):
            print(f"       UNVERIFIED DROPPED: {m['unverified_citations']}")
        if m.get("delivery_note"):
            print(f"       note: {m['delivery_note'][:150]}")


def main() -> int:
    admin = login("admin@crossborder.demo", "DemoAdmin123!")
    failures: list[str] = []

    # ---------------- Path A: low-risk policy question ----------------
    print("=" * 78)
    print("PATH A — low-risk policy question (shopify_inbox channel)")
    sid = new_session(admin, "shopify_inbox")
    out = send_message(admin, sid, "What is the return policy for unopened items?")
    print(f"  run={out['workflow_run_id']} status={out['status']}")
    payload = out.get("output") or {}
    print(f"  requires_human_handoff={payload.get('requires_human_handoff')} "
          f"citation_mode={payload.get('citation_mode')} confidence={payload.get('cited_sources')}")
    delivery = payload.get("delivery") or {}
    print(f"  delivery_status={delivery.get('delivery_status')} delivered_to_customer={delivery.get('delivered_to_customer')}")

    d = detail(admin, sid)
    print(f"  session.status={d['session']['status']}")
    show_messages(d)

    if out["status"] != "completed":
        failures.append(f"path A run status {out['status']} != completed")
    if not payload.get("delivery"):
        failures.append("path A produced no delivery record (draft was stranded)")
    elif delivery.get("delivered_to_customer"):
        failures.append("path A claimed delivery to customer without an integration")
    if d["session"]["status"] != "pending_delivery":
        failures.append(f"path A session status {d['session']['status']} != pending_delivery")
    ai = [m for m in d["messages"] if m["sender"] == "ai_draft"]
    if not ai:
        failures.append("path A produced no ai_draft message")
    else:
        tags = {c.get("citation_tag") for m in ai for c in (m.get("citations") or [])}
        if not tags:
            failures.append("path A draft has no citations")
        if ai[0].get("delivery_status") == "sent":
            failures.append("path A draft marked as sent")

    # ---------------- Path B: refund request -> approval ----------------
    print()
    print("=" * 78)
    print("PATH B — refund request (high risk → approval → delivery)")
    sid2 = new_session(admin, "shopify_inbox")
    out2 = send_message(admin, sid2, "My espresso maker arrived cracked. I want a refund now. Order CB-ORD-1002.")
    print(f"  run={out2['workflow_run_id']} status={out2['status']}")
    payload2 = out2.get("output") or {}
    approval_id = payload2.get("approval_id")
    print(f"  requires_human_handoff={payload2.get('requires_human_handoff')} approval_id={approval_id}")
    print(f"  handoff_reason={payload2.get('handoff_reason')}")

    if out2["status"] != "waiting_approval":
        failures.append(f"path B run status {out2['status']} != waiting_approval")
    if not approval_id:
        failures.append("path B created no approval task")

    if approval_id:
        r = httpx.get(f"{BASE}/approvals", headers=hdr(admin), timeout=30)
        r.raise_for_status()
        pending = [t for t in r.json() if t["id"] == approval_id]
        print(f"  approval listed: {bool(pending)} type={pending[0]['task_type'] if pending else '?'}")

        before = detail(admin, sid2)
        draft_before = [m for m in before["messages"] if m["sender"] == "ai_draft"]
        print(f"  before approval: delivery_status={draft_before[0]['delivery_status'] if draft_before else '?'}")

        r = httpx.post(
            f"{BASE}/approvals/{approval_id}/decision",
            headers=hdr(admin),
            json={"decision": "approved", "comment": "checked policy, acceptable"},
            timeout=60,
        )
        r.raise_for_status()
        decision = r.json()
        post = decision.get("post_approval_delivery") or {}
        print(f"  decision=approved post_approval_delivery.status={post.get('delivery_status')}")
        print(f"  delivered_to_customer={post.get('delivered_to_customer')}")

        after = detail(admin, sid2)
        print(f"  session.status={after['session']['status']}")
        show_messages(after)
        print(f"  tickets: {[(t['ticket_type'], t['status']) for t in after['tickets']]}")

        if not post:
            failures.append("path B approval produced no delivery record")
        elif post.get("delivered_to_customer"):
            failures.append("path B claimed delivery without an integration")
        draft_after = [m for m in after["messages"] if m["sender"] == "ai_draft"]
        if not draft_after or draft_after[0]["delivery_status"] == "draft":
            failures.append("path B approved draft still has delivery_status=draft")

        # Workflow run node log must show the post-approval delivery step.
        run_id = out2["workflow_run_id"]
        r = httpx.get(f"{BASE}/workflows/runs/{run_id}", headers=hdr(admin), timeout=30)
        r.raise_for_status()
        nodes = [(n["step_order"], n["node_name"], n["status"]) for n in r.json()["node_logs"]]
        print(f"  node_logs: {nodes}")
        if not any(n[1] == "deliver_approved_reply" for n in nodes):
            failures.append("path B missing deliver_approved_reply node log")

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
