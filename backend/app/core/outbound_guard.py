"""Centralised outbound SSRF guard with resolve-once IP pinning.

Every operator-supplied URL (custom LLM model endpoints and daily-report webhooks) must be
validated at save time AND enforced at socket-connect time. Validating a hostname once and
later letting httpx resolve it again leaves a DNS-rebinding TOCTOU window where the second
lookup can return 169.254.169.254 or a private RFC1918 address.

`PinnedHTTPTransport` / `PinnedAsyncHTTPTransport` close that window by resolving the host
exactly once inside the transport, validating every returned address, rewriting the
outgoing URL to the approved IP literal, preserving the original `Host` header, and setting
`extensions["sni_hostname"]` (str, matching httpcore 1.0.9 `start_tls`) so TLS certificate
verification still checks the original hostname.
"""

from __future__ import annotations

import ipaddress
import os
import socket
from collections.abc import Callable
from typing import Any
from urllib.parse import urlparse

import httpx

from app.core.config import get_settings

KNOWN_CLOUD_MODEL_HOSTS = frozenset(
    {
        "api.openai.com",
        "api.deepseek.com",
        "generativelanguage.googleapis.com",
        "dashscope.aliyuncs.com",
    }
)

_METADATA_HOSTNAMES = frozenset(
    {
        "metadata.google.internal",
        "metadata",
        "instance-data",
    }
)

# RFC 2544 benchmarking range. Transparent proxies (Clash/mihomo fake-ip, OpenWrt dnsmasq)
# answer every A record with an IP in this range, revealing nothing about the true target.
_FAKE_IP_NETWORK = ipaddress.ip_network("198.18.0.0/15")
_MAX_URL_LEN = 500
_MAX_HOSTNAME_LEN = 253
_PROXY_ENV_VARS = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")


class OutboundPolicyError(RuntimeError):
    """Raised when an outbound request violates SSRF / egress policy."""


def get_allowed_model_hosts() -> set[str]:
    """Allowlisted cloud model hostnames eligible for proxy fake-ip or proxied egress."""
    return set(KNOWN_CLOUD_MODEL_HOSTS) | get_settings().model_outbound_allowed_host_set


def is_host_allowlisted(hostname: str, allowed_hosts: set[str] | None) -> bool:
    """Exact lowercase host match, or leading-dot suffix match (e.g. `.example.com`)."""
    host = (hostname or "").strip().lower().rstrip(".")
    if not host or not allowed_hosts:
        return False
    for raw_entry in allowed_hosts:
        entry = raw_entry.strip().lower().rstrip(".")
        if not entry:
            continue
        if entry.startswith("."):
            suffix = entry
            if host.endswith(suffix) and len(host) > len(suffix):
                return True
        elif host == entry:
            return True
    return False


def has_active_proxy_env() -> bool:
    return any(bool((os.environ.get(var) or "").strip()) for var in _PROXY_ENV_VARS)


def _judge_ip(
    hostname: str,
    ip: ipaddress.IPv4Address | ipaddress.IPv6Address,
    *,
    allow_local: bool,
    allow_fake_ip: bool,
    is_literal: bool,
) -> tuple[bool, str, bool]:
    """Return (ok, reason, is_fake_ip) for a single IP address."""
    if ip.is_link_local or ip.is_multicast or ip.is_unspecified:
        return False, f"目标主机 '{hostname}' 解析到禁止地址 {ip}", False
    if isinstance(ip, ipaddress.IPv4Address) and ip in _FAKE_IP_NETWORK:
        if is_literal:
            return False, f"目标地址 '{hostname}' 位于代理保留段 198.18.0.0/15，请改用真实域名", False
        if allow_fake_ip:
            return True, "ok", True
        return (
            False,
            f"域名 '{hostname}' 解析到代理 fake-ip 保留段 {ip}，未在允许策略内，拒绝外发",
            False,
        )
    if (ip.is_private or ip.is_loopback or ip.is_reserved) and not allow_local:
        return False, f"目标主机 '{hostname}' 不允许指向内网/回环/保留地址 {ip}", False
    return True, "ok", False


def resolve_and_validate_outbound_url(
    url: str,
    *,
    allow_http: bool,
    allow_local: bool,
    allow_fake_ip_for_allowlisted: bool,
    allowed_hosts: set[str] | None = None,
    resolver: Callable[..., Any] | None = None,
) -> tuple[bool, str, list[str], bool]:
    """Resolve and validate an outbound URL.

    Returns `(ok, reason, validated_ips, used_fake_ip)`. Fails closed on DNS errors.
    """
    raw = (url or "").strip()
    if not raw:
        return False, "未提供目标地址", [], False
    if len(raw) > _MAX_URL_LEN:
        return False, f"目标地址过长（>{_MAX_URL_LEN} 字符）", [], False

    parsed = urlparse(raw)
    schemes = {"https", "http"} if allow_http else {"https"}
    if parsed.scheme not in schemes:
        return False, f"仅允许 {sorted(schemes)} 协议，实际为 '{parsed.scheme or '空'}'", [], False

    hostname = (parsed.hostname or "").strip().lower()
    if not hostname:
        return False, "目标地址缺少主机名", [], False
    if len(hostname) > _MAX_HOSTNAME_LEN:
        return False, "主机名过长", [], False
    if hostname in _METADATA_HOSTNAMES:
        return False, f"禁止访问云元数据地址 '{hostname}'", [], False

    if hostname in ("localhost", "::1") or hostname.startswith("127."):
        if allow_local:
            pinned = "::1" if hostname == "::1" else "127.0.0.1"
            return True, "ok", [pinned], False
        return False, f"不允许指向本地回环地址 '{hostname}'", [], False

    # Judge IP literals on themselves without calling DNS, preventing a hostile or proxied
    # resolver from speaking on behalf of 169.254.169.254 or 198.18.0.0/15.
    try:
        literal = ipaddress.ip_address(hostname)
    except ValueError:
        literal = None
    if literal is not None:
        ok, reason, _ = _judge_ip(
            hostname,
            literal,
            allow_local=allow_local,
            allow_fake_ip=False,
            is_literal=True,
        )
        if not ok:
            return False, reason, [], False
        return True, "ok", [str(literal)], False

    lookup = resolver or socket.getaddrinfo
    try:
        infos = lookup(hostname, None)
    except (socket.gaierror, OSError):
        return False, f"域名 '{hostname}' 无法解析，拒绝连接或保存", [], False

    raw_ips = {str(info[4][0]) for info in (infos or []) if info and len(info) >= 5 and info[4]}
    if not raw_ips:
        return False, f"域名 '{hostname}' 未解析出地址", [], False

    allow_fake_ip = allow_fake_ip_for_allowlisted and is_host_allowlisted(hostname, allowed_hosts)
    approved_ips: list[str] = []
    saw_fake_ip = False
    for raw_ip in sorted(raw_ips):
        try:
            ip = ipaddress.ip_address(raw_ip)
        except ValueError:
            continue
        ok, reason, is_fake = _judge_ip(
            hostname,
            ip,
            allow_local=allow_local,
            allow_fake_ip=allow_fake_ip,
            is_literal=False,
        )
        if not ok:
            return False, reason, [], False
        if is_fake:
            saw_fake_ip = True
        else:
            approved_ips.append(str(ip))

    if saw_fake_ip and not approved_ips:
        return True, "ok（白名单域名命中本机代理 fake-ip）", [], True
    if not approved_ips:
        return False, f"域名 '{hostname}' 未解析出可用地址", [], False
    return True, "ok", sorted(approved_ips), False


def _format_host_header(hostname: str, scheme: str, port: int | None) -> str:
    host_part = f"[{hostname}]" if ":" in hostname and not hostname.startswith("[") else hostname
    default_port = 443 if scheme == "https" else 80
    if port is not None and port != default_port:
        return f"{host_part}:{port}"
    return host_part


def _pin_request_to_ip(request: httpx.Request, pinned_ip: str) -> httpx.Request:
    """Rewrite a request so the socket connects to `pinned_ip` while preserving Host & SNI."""
    orig_host = (request.url.host or "").strip()
    orig_port = request.url.port
    scheme = request.url.scheme

    # If the original URL already used an IP literal, no Host/SNI rewrite is necessary.
    try:
        ipaddress.ip_address(orig_host.strip("[]"))
        return request
    except ValueError:
        pass

    pinned_url_host = f"[{pinned_ip}]" if ":" in pinned_ip else pinned_ip
    pinned_url = request.url.copy_with(host=pinned_url_host)

    headers = request.headers.copy()
    headers["Host"] = _format_host_header(orig_host, scheme, orig_port)

    extensions = dict(request.extensions)
    if scheme == "https":
        extensions["sni_hostname"] = orig_host

    return httpx.Request(
        method=request.method,
        url=pinned_url,
        headers=headers,
        stream=request.stream,
        extensions=extensions,
    )


class PinnedHTTPTransport(httpx.HTTPTransport):
    """Sync httpx transport that resolves & validates DNS once and pins the socket IP."""

    def __init__(
        self,
        *,
        allow_http: bool,
        allow_local: bool,
        allow_fake_ip_for_allowlisted: bool = False,
        allowed_hosts: set[str] | None = None,
        resolver: Callable[..., Any] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self._allow_http = allow_http
        self._allow_local = allow_local
        self._allow_fake_ip = allow_fake_ip_for_allowlisted
        self._allowed_hosts = allowed_hosts
        self._resolver = resolver

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        ok, reason, ips, used_fake_ip = resolve_and_validate_outbound_url(
            str(request.url),
            allow_http=self._allow_http,
            allow_local=self._allow_local,
            allow_fake_ip_for_allowlisted=self._allow_fake_ip,
            allowed_hosts=self._allowed_hosts,
            resolver=self._resolver or socket.getaddrinfo,
        )
        if not ok:
            raise OutboundPolicyError(reason)
        if used_fake_ip:
            # Transparent proxies map fake-ip by hostname; only allowlisted hosts reach here.
            return super().handle_request(request)
        return super().handle_request(_pin_request_to_ip(request, ips[0]))


class PinnedAsyncHTTPTransport(httpx.AsyncHTTPTransport):
    """Async httpx transport that resolves & validates DNS once and pins the socket IP."""

    def __init__(
        self,
        *,
        allow_http: bool,
        allow_local: bool,
        allow_fake_ip_for_allowlisted: bool = False,
        allowed_hosts: set[str] | None = None,
        resolver: Callable[..., Any] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self._allow_http = allow_http
        self._allow_local = allow_local
        self._allow_fake_ip = allow_fake_ip_for_allowlisted
        self._allowed_hosts = allowed_hosts
        self._resolver = resolver

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        ok, reason, ips, used_fake_ip = resolve_and_validate_outbound_url(
            str(request.url),
            allow_http=self._allow_http,
            allow_local=self._allow_local,
            allow_fake_ip_for_allowlisted=self._allow_fake_ip,
            allowed_hosts=self._allowed_hosts,
            resolver=self._resolver or socket.getaddrinfo,
        )
        if not ok:
            raise OutboundPolicyError(reason)
        if used_fake_ip:
            return await super().handle_async_request(request)
        return await super().handle_async_request(_pin_request_to_ip(request, ips[0]))
