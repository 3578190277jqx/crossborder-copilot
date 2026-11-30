"""Outbound webhook dispatch with SSRF protection.

The report page lets an operator paste a webhook URL. Sending a POST to an operator-supplied
URL from inside our network is a textbook SSRF primitive (cloud metadata, internal admin
panels, Redis on localhost). `validate_webhook_url` is therefore mandatory before any send:

  - scheme must be https (DingTalk / Feishu / Slack all support https)
  - hostname must not resolve to a private / loopback / link-local / reserved address
  - explicit deny list for well-known metadata endpoints

DNS is resolved and checked here (not inside httpx), so a hostname that resolves to
169.254.169.254 is rejected before a socket is opened. This does not defend against DNS
rebinding between check and connect; that is documented as a known limitation rather than
claimed as solved.
"""

from __future__ import annotations

import ipaddress
import socket
from typing import Any
from urllib.parse import urlparse

import httpx

_BLOCKED_HOSTNAMES = {
    "localhost",
    "metadata.google.internal",
    "metadata",
    "instance-data",
}

_ALLOWED_SCHEMES = {"https"}
_MAX_HOSTNAME_LEN = 253


def _is_public_ip(raw: str) -> bool:
    try:
        ip = ipaddress.ip_address(raw)
    except ValueError:
        return False
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    )


def validate_webhook_url(url: str, *, allow_http: bool = False) -> tuple[bool, str]:
    """Return (ok, reason). Reason is a user-facing explanation, in Chinese, when not ok."""
    candidate = (url or "").strip()
    if not candidate:
        return False, "未提供 webhook 地址"
    if len(candidate) > 500:
        return False, "webhook 地址过长（>500 字符）"

    parsed = urlparse(candidate)
    schemes = {"https", "http"} if allow_http else _ALLOWED_SCHEMES
    if parsed.scheme not in schemes:
        return False, f"仅允许 {sorted(schemes)} 协议，实际为 '{parsed.scheme or '空'}'"
    if not parsed.hostname:
        return False, "webhook 地址缺少主机名"
    hostname = parsed.hostname
    if len(hostname) > _MAX_HOSTNAME_LEN:
        return False, "主机名过长"
    if hostname.lower() in _BLOCKED_HOSTNAMES:
        return False, f"主机名 '{hostname}' 属于内部地址，禁止外发"

    if not _is_public_ip(hostname):
        try:
            infos = socket.getaddrinfo(hostname, None)
        except socket.gaierror:
            return False, f"域名 '{hostname}' 无法解析"
        resolved = {info[4][0] for info in infos if info[4]}
        if not resolved:
            return False, f"域名 '{hostname}' 未解析出地址"
        blocked = [ip for ip in resolved if not _is_public_ip(ip)]
        if blocked:
            return False, f"域名 '{hostname}' 解析到内网/保留地址 {blocked[0]}，禁止外发"
    return True, "ok"


def post_webhook(url: str, payload: dict[str, Any], *, timeout: float = 8.0) -> dict[str, Any]:
    """POST JSON to a validated URL. Never raises: the outcome is always reported truthfully."""
    ok, reason = validate_webhook_url(url)
    if not ok:
        return {"ok": False, "status": "blocked", "error": reason, "http_status": None}

    try:
        resp = httpx.post(url, json=payload, timeout=timeout, follow_redirects=False)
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
