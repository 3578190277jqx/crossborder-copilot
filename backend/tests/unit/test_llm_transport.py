"""Local model traffic must not be routed through a system proxy.

A proxy - or a Clash-style TUN adapter - that intercepts 127.0.0.1 turns a healthy local
Ollama into `502 Bad Gateway` on embeddings and a hang on chat, which then surfaces as an
empty `ReadTimeout`. Cloud providers keep honouring proxy settings, because reaching them
may legitimately need one.
"""

from __future__ import annotations

import asyncio

import httpx
import pytest

from app.llm.providers import is_local_endpoint, model_http_client


@pytest.mark.parametrize(
    "base_url",
    [
        "http://127.0.0.1:11434",
        "http://localhost:11434",
        "http://[::1]:11434",
        "http://0.0.0.0:11434",
        "http://host.docker.internal:11434",
        "http://192.168.1.9:11434",
        "http://10.0.0.5:8000",
        "http://172.20.0.3:11434",
    ],
)
def test_loopback_and_private_endpoints_are_local(base_url):
    assert is_local_endpoint(base_url) is True


@pytest.mark.parametrize(
    "base_url",
    [
        "https://api.deepseek.com",
        "https://generativelanguage.googleapis.com",
        "https://api.openai.com/v1",
        "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "not a url",
        "",
    ],
)
def test_public_endpoints_are_not_local(base_url):
    assert is_local_endpoint(base_url) is False


def _capture_client_kwargs(monkeypatch, base_url):
    captured: dict = {}
    real_client = httpx.AsyncClient

    def spy(*args, **kwargs):  # noqa: ANN002, ANN003, ANN202
        captured.update(kwargs)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", spy)
    client = model_http_client(base_url, 10.0)
    asyncio.run(client.aclose())
    return captured


def test_local_endpoint_ignores_proxy_environment(monkeypatch):
    kwargs = _capture_client_kwargs(monkeypatch, "http://127.0.0.1:11434")
    assert kwargs["trust_env"] is False
    assert kwargs["timeout"] == 10.0


def test_docker_host_alias_also_ignores_proxy_environment(monkeypatch):
    kwargs = _capture_client_kwargs(monkeypatch, "http://host.docker.internal:11434")
    assert kwargs["trust_env"] is False


def test_cloud_provider_still_honours_proxy_environment(monkeypatch):
    kwargs = _capture_client_kwargs(monkeypatch, "https://api.deepseek.com")
    assert kwargs["trust_env"] is True
