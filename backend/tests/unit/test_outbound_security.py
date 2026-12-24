"""Regression tests closing the outbound SSRF / DNS-rebinding / fake-ip boundary."""

from __future__ import annotations

import asyncio
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx
import pytest

import app.core.security as security_module
import app.services.webhook_service as webhook_module
from app.core.config import get_settings
from app.core.outbound_guard import (
    OutboundPolicyError,
    PinnedAsyncHTTPTransport,
    PinnedHTTPTransport,
    _pin_request_to_ip,
    is_host_allowlisted,
)
from app.llm.gateway import llm_gateway
from app.llm.providers import model_http_client


def _login(client, email: str, password: str) -> str:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def test_unresolvable_model_hostname_fails_closed(client, monkeypatch):
    def failing_dns(host, port, *args, **kwargs):
        raise socket.gaierror("Name or service not known")

    monkeypatch.setattr(security_module.socket, "getaddrinfo", failing_dns)

    ok, reason = security_module.validate_model_base_url(
        "deepseek", "https://nonexistent.invalid/v1"
    )
    assert ok is False
    assert "无法解析" in reason

    tok = _login(client, "admin@crossborder.demo", "DemoAdmin123!")
    resp = client.post(
        "/api/v1/models/configs",
        headers={"Authorization": f"Bearer {tok}"},
        json={
            "provider": "deepseek",
            "display_name": "Bad DNS",
            "model_name": "deepseek-chat",
            "base_url": "https://nonexistent.invalid/v1",
            "api_key": "sk-test-1234",
        },
    )
    assert resp.status_code == 400
    assert "无法解析" in resp.json()["detail"]


def test_fake_ip_allowed_only_for_allowlisted_hosts_and_policy(monkeypatch):
    settings = get_settings()

    def fake_ip_dns(host, port, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("198.18.0.170", 0))]

    monkeypatch.setattr(security_module.socket, "getaddrinfo", fake_ip_dns)

    # Non-allowlisted host is rejected even in dev/test.
    monkeypatch.setattr(settings, "app_env", "development")
    monkeypatch.setattr(settings, "outbound_allow_fake_ip_proxy", False)
    ok_other, reason_other = security_module.validate_model_base_url(
        "openai_compatible", "https://evil-proxy-target.example/v1"
    )
    assert ok_other is False
    assert "fake-ip" in reason_other

    # Allowlisted host works in dev/test.
    ok_dev, reason_dev = security_module.validate_model_base_url(
        "deepseek", "https://api.deepseek.com/v1"
    )
    assert ok_dev is True
    assert "fake-ip" in reason_dev

    # In production, fake-ip is rejected unless explicitly enabled.
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "outbound_allow_fake_ip_proxy", False)
    ok_prod_off, _ = security_module.validate_model_base_url(
        "deepseek", "https://api.deepseek.com/v1"
    )
    assert ok_prod_off is False

    monkeypatch.setattr(settings, "outbound_allow_fake_ip_proxy", True)
    ok_prod_on, _ = security_module.validate_model_base_url(
        "deepseek", "https://api.deepseek.com/v1"
    )
    assert ok_prod_on is True


def test_custom_model_outbound_allowlist_supports_exact_and_suffix(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "outbound_allow_fake_ip_proxy", True)
    monkeypatch.setattr(
        settings,
        "model_outbound_allowed_hosts",
        "llm.mycorp.com, .trusted-llm.example",
    )

    assert is_host_allowlisted("llm.mycorp.com", settings.model_outbound_allowed_host_set) is True
    assert is_host_allowlisted("eu.trusted-llm.example", settings.model_outbound_allowed_host_set) is True
    assert is_host_allowlisted("trusted-llm.example", settings.model_outbound_allowed_host_set) is False

    def fake_ip_dns(host, port, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("198.18.0.42", 0))]

    monkeypatch.setattr(security_module.socket, "getaddrinfo", fake_ip_dns)
    ok_exact, _ = security_module.validate_model_base_url(
        "openai_compatible", "https://llm.mycorp.com/v1"
    )
    ok_suffix, _ = security_module.validate_model_base_url(
        "openai_compatible", "https://eu.trusted-llm.example/v1"
    )
    assert ok_exact is True
    assert ok_suffix is True


def test_pin_request_preserves_host_header_and_sni_for_https():
    req = httpx.Request("POST", "https://api.deepseek.com:8443/v1/chat/completions")
    pinned = _pin_request_to_ip(req, "93.184.216.34")
    assert pinned.url.host == "93.184.216.34"
    assert pinned.url.port == 8443
    assert pinned.headers["Host"] == "api.deepseek.com:8443"
    assert pinned.extensions["sni_hostname"] == "api.deepseek.com"
    assert isinstance(pinned.extensions["sni_hostname"], str)


def test_pinned_sync_and_async_transports_resolve_once_and_block_rebinding(monkeypatch):
    # Sync transport: call 1 returns 93.184.216.34, call 2 would return metadata 169.254.169.254.
    sync_calls = 0

    def rebinding_dns_sync(host, port, *args, **kwargs):
        nonlocal sync_calls
        sync_calls += 1
        ip = "93.184.216.34" if sync_calls == 1 else "169.254.169.254"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0))]

    seen_sync: list[tuple[str, str, str | None]] = []

    def fake_super_sync(self, request: httpx.Request) -> httpx.Response:
        seen_sync.append(
            (request.url.host, request.headers.get("Host", ""), request.extensions.get("sni_hostname"))
        )
        return httpx.Response(200, json={"ok": True})

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", fake_super_sync)
    sync_transport = PinnedHTTPTransport(
        allow_http=False,
        allow_local=False,
        allow_fake_ip_for_allowlisted=False,
        resolver=rebinding_dns_sync,
    )
    resp = sync_transport.handle_request(httpx.Request("POST", "https://rebind.example/hook"))
    assert resp.status_code == 200
    assert sync_calls == 1
    assert seen_sync == [("93.184.216.34", "rebind.example", "rebind.example")]

    # Async transport: same single-lookup pinning guarantee.
    async_calls = 0

    def rebinding_dns_async(host, port, *args, **kwargs):
        nonlocal async_calls
        async_calls += 1
        ip = "93.184.216.34" if async_calls == 1 else "169.254.169.254"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0))]

    seen_async: list[tuple[str, str, str | None]] = []

    async def fake_super_async(self, request: httpx.Request) -> httpx.Response:
        seen_async.append(
            (request.url.host, request.headers.get("Host", ""), request.extensions.get("sni_hostname"))
        )
        return httpx.Response(200, json={"ok": True})

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", fake_super_async)
    async_transport = PinnedAsyncHTTPTransport(
        allow_http=False,
        allow_local=False,
        allow_fake_ip_for_allowlisted=False,
        resolver=rebinding_dns_async,
    )
    resp_async = asyncio.run(
        async_transport.handle_async_request(httpx.Request("POST", "https://api.deepseek.com/v1/chat"))
    )
    assert resp_async.status_code == 200
    assert async_calls == 1
    assert seen_async == [("93.184.216.34", "api.deepseek.com", "api.deepseek.com")]


def test_pinned_transport_against_real_local_http_server():
    observed: dict[str, str] = {}

    class _Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            observed["host"] = self.headers.get("Host", "")
            length = int(self.headers.get("Content-Length", "0"))
            observed["body"] = self.rfile.read(length).decode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"received": true}')

        def log_message(self, fmt, *args):  # noqa: A002
            return

    server = HTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        calls = 0

        def local_dns(host, port_arg, *args, **kwargs):
            nonlocal calls
            calls += 1
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 0))]

        transport = PinnedHTTPTransport(
            allow_http=True,
            allow_local=True,
            allow_fake_ip_for_allowlisted=False,
            resolver=local_dns,
        )
        with httpx.Client(transport=transport, trust_env=False, follow_redirects=False) as client:
            res = client.post(
                f"http://pinned.example.test:{port}/hook",
                json={"event": "ping"},
            )
        assert res.status_code == 200
        assert res.json() == {"received": True}
        assert calls == 1
        assert observed["host"] == f"pinned.example.test:{port}"
        assert json.loads(observed["body"]) == {"event": "ping"}
    finally:
        server.shutdown()
        server.server_close()


def test_post_webhook_blocks_private_dns_and_does_not_follow_redirect(monkeypatch):
    def private_dns(host, port, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.8", 0))]

    monkeypatch.setattr(webhook_module.socket, "getaddrinfo", private_dns)
    blocked = webhook_module.post_webhook("https://internal.example/hook", {"a": 1})
    assert blocked["ok"] is False
    assert blocked["status"] == "blocked"
    assert blocked["http_status"] is None

    # Redirect target 169.254.169.254 must never be followed.
    class _RedirectHandler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            self.send_response(302)
            self.send_header("Location", "http://169.254.169.254/latest/meta-data/")
            self.end_headers()

        def log_message(self, fmt, *args):  # noqa: A002
            return

    server = HTTPServer(("127.0.0.1", 0), _RedirectHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        visited: list[str] = []

        def stub_post_client(self, request: httpx.Request) -> httpx.Response:
            visited.append(request.url.host)
            return httpx.Response(302, headers={"Location": "http://169.254.169.254/latest/meta-data/"})

        monkeypatch.setattr(httpx.HTTPTransport, "handle_request", stub_post_client)
        monkeypatch.setattr(
            webhook_module.socket,
            "getaddrinfo",
            lambda host, p, *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))],
        )
        res = webhook_module.post_webhook(f"https://hooks.example.com:{port}/hook", {"ok": 1})
        assert res["ok"] is False
        assert res["http_status"] == 302
        assert visited == ["93.184.216.34"]
    finally:
        server.shutdown()
        server.server_close()


def test_proxied_model_client_rejects_non_allowlisted_host(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:7890")
    monkeypatch.setattr(
        security_module.socket,
        "getaddrinfo",
        lambda host, port, *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))],
    )
    with pytest.raises(OutboundPolicyError, match="白名单"):
        model_http_client("https://arbitrary-untrusted.example/v1", 5.0, provider="openai_compatible")


def test_llm_gateway_test_connection_blocks_metadata_without_network(monkeypatch):
    called = False

    async def fail_if_called(*args, **kwargs):
        nonlocal called
        called = True
        raise AssertionError("network must not be called for blocked URL")

    monkeypatch.setattr("app.llm.gateway.call_openai_compatible_chat", fail_if_called)
    res = asyncio.run(
        llm_gateway.test_connection(
            provider="openai",
            model="gpt-4o-mini",
            base_url="http://169.254.169.254/latest/meta-data/",
            api_key="sk-test",
        )
    )
    assert res["ok"] is False
    assert called is False


def test_127_prefixed_hostname_is_dns_validated(monkeypatch):
    calls = 0

    def metadata_dns(host, port, *args, **kwargs):
        nonlocal calls
        calls += 1
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 0))]

    monkeypatch.setattr(security_module.socket, "getaddrinfo", metadata_dns)
    ok, reason = security_module.validate_model_base_url("ollama", "http://127.evil.com:11434")
    assert ok is False
    assert calls == 1
    assert "169.254.169.254" in reason
