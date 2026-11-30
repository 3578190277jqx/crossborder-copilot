"""Tests for integration probes: verdict mapping, no-request guarantees, real HTTP path.

The probe is the tool a merchant uses to check their own credentials, so its verdicts must be
exact and it must never contact anything it is not configured to contact.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx
import pytest

from app.core.config import get_settings
from app.services import integration_probe as probe


@pytest.fixture()
def configured_shopify(monkeypatch):
    monkeypatch.setattr(get_settings(), "shopify_shop_domain", "acme.myshopify.com")
    monkeypatch.setattr(get_settings(), "shopify_access_token", "shpat_valid")


def _fake_get(status: int, body: dict | None = None, capture: list | None = None):
    def _get(url, headers=None, timeout=None, follow_redirects=None):  # noqa: A002
        if capture is not None:
            capture.append({"url": url, "headers": headers or {}})
        return httpx.Response(status, json=body or {}, request=httpx.Request("GET", url))

    return _get


# ------------------------------------------------------------------ no-request guarantees


def test_unconfigured_channel_sends_nothing(monkeypatch):
    monkeypatch.setattr(get_settings(), "shopify_shop_domain", "")
    monkeypatch.setattr(get_settings(), "shopify_access_token", "")
    monkeypatch.setattr(httpx, "get", lambda *a, **k: pytest.fail("must not contact the network"))

    result = probe.probe_channel("shopify")
    assert result["verdict"] == "not_configured"
    assert result["sent"] is False
    assert "shop_domain" in result["missing"][0]


def test_offline_check_never_touches_network(monkeypatch):
    monkeypatch.setattr(httpx, "get", lambda *a, **k: pytest.fail("offline mode must not send"))
    monkeypatch.setattr(get_settings(), "shopify_shop_domain", "acme.myshopify.com")
    monkeypatch.setattr(get_settings(), "shopify_access_token", "shpat_valid")

    payload = probe.offline_check()
    assert payload["summary"]["total"] >= 5
    assert all("verdict" in r for r in payload["results"])


def test_csv_channel_needs_no_network(monkeypatch):
    monkeypatch.setattr(httpx, "get", lambda *a, **k: pytest.fail("csv_file must not probe"))
    result = probe.probe_channel("csv_file")
    assert result["verdict"] == "ok"
    assert result["sent"] is False


def test_unknown_channel_is_unsupported():
    result = probe.probe_channel("temu")
    assert result["verdict"] == "unsupported"
    assert result["sent"] is False


# ------------------------------------------------------------------ verdict mapping


@pytest.mark.parametrize(
    ("status", "verdict"),
    [(200, "ok"), (204, "ok"), (401, "unauthorized"), (403, "forbidden"), (404, "not_found"), (500, "http_error")],
)
def test_status_maps_to_verdict(configured_shopify, monkeypatch, status, verdict):
    monkeypatch.setattr(httpx, "get", _fake_get(status))
    result = probe.probe_channel("shopify")
    assert result["verdict"] == verdict
    assert result["http_status"] == status
    assert result["sent"] is True


def test_probe_builds_expected_url_and_header(configured_shopify, monkeypatch):
    captured: list[dict] = []
    monkeypatch.setattr(httpx, "get", _fake_get(200, capture=captured))
    monkeypatch.setattr(get_settings(), "shopify_api_version", "2024-10")

    probe.probe_channel("shopify")

    assert captured[0]["url"] == "https://acme.myshopify.com/admin/api/2024-10/shop.json"
    assert captured[0]["headers"]["X-Shopify-Access-Token"] == "shpat_valid"


def test_network_failure_maps_to_unreachable(configured_shopify, monkeypatch):
    def boom(*a, **k):
        raise httpx.ConnectError("dns failure")

    monkeypatch.setattr(httpx, "get", boom)
    result = probe.probe_channel("shopify")
    assert result["verdict"] == "unreachable"
    assert "ConnectError" in result["detail"]


def test_ebay_probe_uses_bearer_prefix(monkeypatch):
    monkeypatch.setattr(get_settings(), "ebay_access_token", "ebay_tok")
    captured: list[dict] = []
    monkeypatch.setattr(httpx, "get", _fake_get(200, capture=captured))

    probe.probe_channel("ebay")
    assert captured[0]["headers"]["Authorization"] == "Bearer ebay_tok"
    assert captured[0]["url"] == "https://api.ebay.com/sell/inventory/v1/inventory_item?limit=1"


def test_tiktok_states_it_cannot_be_probed(monkeypatch):
    monkeypatch.setattr(get_settings(), "tiktok_access_token", "tt_tok")
    monkeypatch.setattr(httpx, "get", lambda *a, **k: pytest.fail("no probe endpoint exists"))

    result = probe.probe_channel("tiktok_shop")
    assert result["verdict"] == "unsupported"
    assert result["sent"] is False
    assert "签名" in result["detail"]


# ------------------------------------------------------------------ real HTTP path


class _Handler(BaseHTTPRequestHandler):
    seen_headers: list[dict] = []
    status = 200

    def do_GET(self):  # noqa: N802 - http.server API
        _Handler.seen_headers.append(dict(self.headers))
        body = json.dumps({"inventoryItems": []}).encode()
        self.send_response(_Handler.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):  # silence test output
        pass


@pytest.fixture()
def local_server():
    server = HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def test_probe_against_real_local_http_server(monkeypatch, local_server):
    """End-to-end through a real socket: proves the probe path, not just the mocked branch."""
    _Handler.status = 200
    _Handler.seen_headers = []
    monkeypatch.setattr(get_settings(), "ebay_access_token", "ebay_live_tok")
    monkeypatch.setattr(get_settings(), "ebay_endpoint", local_server)

    result = probe.probe_channel("ebay", timeout=5)

    assert result["verdict"] == "ok"
    assert result["http_status"] == 200
    assert result["probe_url"] == f"{local_server}/sell/inventory/v1/inventory_item?limit=1"
    assert _Handler.seen_headers, "the local server never received a request"
    assert _Handler.seen_headers[0].get("Authorization") == "Bearer ebay_live_tok"


def test_probe_reports_real_401_from_local_server(monkeypatch, local_server):
    _Handler.status = 401
    monkeypatch.setattr(get_settings(), "ebay_access_token", "expired_tok")
    monkeypatch.setattr(get_settings(), "ebay_endpoint", local_server)

    result = probe.probe_channel("ebay", timeout=5)

    assert result["verdict"] == "unauthorized"
    assert result["http_status"] == 401
    assert "过期" in result["detail"]


def test_probe_all_summarises_counts(monkeypatch):
    monkeypatch.setattr(httpx, "get", _fake_get(401))
    payload = probe.probe_all()
    assert payload["summary"]["ok"] >= 1  # csv_file is always ok
    assert "failed" in payload["summary"]
