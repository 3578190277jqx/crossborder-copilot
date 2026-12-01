"""End-to-end verification for Workflow A's publish step (product listing → marketplace).

Invariants that the UI cannot fake:
  L1  /products/publish/channels reports csv_file usable and names the missing credential for
      every unconfigured platform (no channel claims configured without a credential)
  L2  publishing to an unconfigured platform records not_configured and sends nothing
  L3  csv_file channel produces a real file and status exported_file_only
  L4  an unapproved product is refused with 403 (HITL stays mandatory)
  L5  an unknown channel is refused with 400
  L6  GET /products/{id}/exports lists the audit rows with channel + delivery_status

Usage:
    ./.venv/Scripts/python.exe scripts/listing_e2e.py
"""

from __future__ import annotations

import os
import sys

import httpx
from sqlalchemy import select

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1]))

API_URL = os.getenv("CROSSBORDER_ACCEPTANCE_API_URL", "http://127.0.0.1:8000").rstrip("/")
BASE = f"{API_URL}/api/v1"


def login(email: str, password: str) -> str:
    r = httpx.post(f"{BASE}/auth/login", json={"email": email, "password": password}, timeout=30)
    r.raise_for_status()
    return r.json()["access_token"]


def main() -> int:
    token = login("admin@crossborder.demo", "DemoAdmin123!")
    h = {"Authorization": f"Bearer {token}"}
    failures: list[str] = []

    print("=" * 78)
    print("L1 — publish channel status")
    channels = httpx.get(f"{BASE}/products/publish/channels", headers=h, timeout=30).json()
    by_channel = {c["channel"]: c for c in channels}
    for c in channels:
        flag = "OK " if c["configured"] else "NC "
        print(f"  {flag}{c['channel']:<16} missing={c['missing']}")
    if not by_channel.get("csv_file", {}).get("configured"):
        failures.append("L1 csv_file must always be usable")
    for ch in ("shopify", "amazon_sp_api", "tiktok_shop", "ebay"):
        entry = by_channel.get(ch)
        if entry is None:
            failures.append(f"L1 channel {ch} missing from status payload")
        elif entry["configured"]:
            failures.append(f"L1 {ch} is configured; run this smoke test against an offline demo instance")
        elif not entry["missing"]:
            failures.append(f"L1 {ch} unconfigured but names no missing credential")

    if failures:
        return _report(failures)

    print()
    print("=" * 78)
    products = httpx.get(f"{BASE}/products", headers=h, timeout=30).json()
    published = [p for p in products if p["status"] in ("approved", "exported")]
    unapproved = [p for p in products if p["status"] not in ("approved", "exported")]
    print(f"products: {len(products)} | publishable: {len(published)} | blocked by status: {len(unapproved)}")
    if not published:
        print("  no approved/exported product available; cannot verify publish path")
        failures.append("L2 requires at least one approved/exported product")
        return _report(failures)

    target = published[0]
    print(f"  target: {target['sku']} ({target['status']})")

    print()
    print("L2 — publish to unconfigured platform (Shopify)")
    r = httpx.post(
        f"{BASE}/products/{target['id']}/publish", headers=h, json={"channel": "shopify"}, timeout=60
    )
    print(f"  status={r.status_code}")
    if r.status_code != 200:
        failures.append(f"L2 expected 200, got {r.status_code}: {r.text[:120]}")
    else:
        out = r.json()["publish"]
        print(f"  delivery_status={out['delivery_status']} http_status={out['http_status']}")
        print(f"  error: {out['error_message'][:110]}")
        if out["delivery_status"] != "not_configured":
            failures.append(f"L2 expected not_configured, got {out['delivery_status']}")
        if out["http_status"] is not None:
            failures.append("L2 nothing was sent, so http_status must be null")
        if "shop_domain" not in out["error_message"]:
            failures.append("L2 error must name the missing credential")

    print()
    print("L2b — dry run writes no audit row (both csv_file and platform channels)")
    exports_before = len(httpx.get(f"{BASE}/products/{target['id']}/exports", headers=h, timeout=30).json())
    for channel in ("shopify", "csv_file"):
        r = httpx.post(
            f"{BASE}/products/{target['id']}/publish",
            headers=h,
            json={"channel": channel, "dry_run": True},
            timeout=60,
        )
        r.raise_for_status()
        dry = r.json()
        print(f"  {channel:<10} reason={dry['reason']} preview={str(dry.get('preview'))[:80]}")
        if dry["publish"] is not None:
            failures.append(f"L2b dry run on {channel} returned an audit row")
    exports_after = len(httpx.get(f"{BASE}/products/{target['id']}/exports", headers=h, timeout=30).json())
    print(f"  exports before={exports_before} after={exports_after}")
    if exports_before != exports_after:
        failures.append("L2b dry run wrote an audit row")

    print()
    print("L3 — csv_file channel writes a real artifact")
    r = httpx.post(
        f"{BASE}/products/{target['id']}/publish", headers=h, json={"channel": "csv_file"}, timeout=60
    )
    r.raise_for_status()
    csv_out = r.json()["publish"]
    print(f"  delivery_status={csv_out['delivery_status']} download={csv_out['download_url']}")
    if csv_out["delivery_status"] != "exported_file_only":
        failures.append(f"L3 expected exported_file_only, got {csv_out['delivery_status']}")
    if not csv_out["download_url"]:
        failures.append("L3 csv export produced no download url")
    else:
        dl = httpx.get(f"{API_URL}{csv_out['download_url']}", headers=h, timeout=30)
        print(f"  download status={dl.status_code} bytes={len(dl.content)}")
        if dl.status_code != 200 or len(dl.content) < 50:
            failures.append("L3 downloaded CSV is empty or missing")
        elif "sku" not in dl.text.splitlines()[0]:
            failures.append("L3 CSV header does not look like a listing export")

    print()
    print("L4 — unapproved product is refused (HITL gate)")
    if unapproved:
        r = httpx.post(
            f"{BASE}/products/{unapproved[0]['id']}/publish", headers=h, json={"channel": "csv_file"}, timeout=60
        )
        print(f"  {unapproved[0]['sku']} ({unapproved[0]['status']}) -> {r.status_code} {(r.json().get('detail') or '')[:90]}")
        if r.status_code != 403:
            failures.append(f"L4 expected 403 for unapproved product, got {r.status_code}")
    else:
        print("  no unapproved product available to test the gate")

    print()
    print("L5 — unknown channel is refused")
    r = httpx.post(
        f"{BASE}/products/{target['id']}/publish", headers=h, json={"channel": "temu"}, timeout=60
    )
    print(f"  status={r.status_code} detail={(r.json().get('detail') or '')[:90]}")
    if r.status_code != 400:
        failures.append(f"L5 expected 400 for unknown channel, got {r.status_code}")

    print()
    print("L6 — export audit trail")
    rows = httpx.get(f"{BASE}/products/{target['id']}/exports", headers=h, timeout=30).json()
    print(f"  rows={len(rows)}")
    for row in rows[:5]:
        print(
            f"    {row['channel']:<14} {row['delivery_status']:<20} http={row['http_status']} "
            f"ext={row['external_id'] or '-'}"
        )
    if len(rows) < 2:
        failures.append("L6 expected both a not_configured and a csv_file audit row")
    channels_seen = {r["channel"] for r in rows}
    if "csv_file" not in channels_seen:
        failures.append("L6 csv_file audit row missing")
    if "shopify" not in channels_seen:
        failures.append("L6 shopify audit row missing (refused attempt must still be auditable)")

    print()
    print("L7 — integration probes (no request without credentials)")
    health = httpx.get(f"{BASE}/products/publish/channels/health", headers=h, timeout=60).json()
    for r in health["results"]:
        print(f"  {r['channel']:<16} verdict={r['verdict']:<16} sent={r['sent']}")
    print(f"  summary={health['summary']}")
    for r in health["results"]:
        if r["verdict"] == "not_configured" and r["sent"]:
            failures.append(f"L7 {r['channel']} is unconfigured but reported sent=true")
        if r["verdict"] == "ok" and r["channel"] != "csv_file":
            failures.append(f"L7 {r['channel']} claims ok without credentials")
    single = httpx.post(f"{BASE}/products/publish/channels/shopify/test", headers=h, timeout=60).json()
    print(f"  single shopify: verdict={single['verdict']} sent={single['sent']} detail={single['detail'][:60]}")
    if single["verdict"] != "not_configured" or single["sent"]:
        failures.append("L7 single-channel probe on unconfigured shopify must be not_configured/sent=false")

    return _report(failures)


def _report(failures: list[str]) -> int:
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
