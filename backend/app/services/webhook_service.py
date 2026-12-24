"""Outbound webhook dispatch with SSRF protection and resolve-once IP pinning.

The report page lets an operator paste a webhook URL. Sending a POST to an operator-supplied
URL from inside our network is a textbook SSRF primitive (cloud metadata, internal admin
panels, Redis on localhost). `validate_webhook_url` is therefore mandatory before saving or
sending, and `post_webhook` binds the TCP socket to the validated IP inside `PinnedHTTPTransport`
so DNS rebinding between check and connect cannot redirect the request to an internal address.

  - scheme must be https (unless `allow_http=True` is explicitly set for local testing)
  - hostname must resolve cleanly (fails closed on DNS error)
  - resolved IPs must all be public (no private / loopback / link-local / reserved / fake-ip)
  - redirects are disabled (`follow_redirects=False`)
  - proxy env vars are ignored (`trust_env=False`) so outbound requests cannot bypass pinning
"""

from __future__ import annotations

import socket
from typing import Any

import httpx

from app.core.config import get_settings
from app.core.outbound_guard import (
    OutboundPolicyError,
    PinnedHTTPTransport,
    resolve_and_validate_outbound_url,
)


def validate_webhook_url(url: str, *, allow_http: bool = False) -> tuple[bool, str]:
    """Return (ok, reason). Reason is a user-facing explanation, in Chinese, when not ok."""
    ok, reason, _ips, _used_fake_ip = resolve_and_validate_outbound_url(
        url,
        allow_http=allow_http,
        allow_local=False,
        allow_fake_ip_for_allowlisted=False,
        resolver=socket.getaddrinfo,
    )
    return ok, reason


def post_webhook(
    url: str,
    payload: dict[str, Any],
    *,
    timeout: float = 8.0,
    allow_http: bool | None = None,
) -> dict[str, Any]:
    """POST JSON to a validated URL using resolve-once IP pinning. Never raises."""
    effective_allow_http = get_settings().webhook_allow_http if allow_http is None else allow_http
    transport = PinnedHTTPTransport(
        allow_http=effective_allow_http,
        allow_local=False,
        allow_fake_ip_for_allowlisted=False,
        resolver=socket.getaddrinfo,
    )
    try:
        with httpx.Client(
            timeout=timeout,
            follow_redirects=False,
            trust_env=False,
            transport=transport,
        ) as client:
            resp = client.post(url, json=payload)
    except OutboundPolicyError as exc:
        return {"ok": False, "status": "blocked", "error": str(exc), "http_status": None}
    except httpx.HTTPError as exc:
        return {"ok": False, "status": "error", "error": f"{type(exc).__name__}: {exc}", "http_status": None}

    if 200 <= resp.status_code < 300:
        return {"ok": True, "status": "delivered", "error": "", "http_status": resp.status_code}
    return {
        "ok": False,
        "status": "error",
        "error": f"HTTP {resp.status_code}: {resp.text[:180]}",
        "http_status": resp.status_code,
    }
