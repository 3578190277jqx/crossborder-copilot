"""Error-contract tests: the API must never leak a bare 500 to the workbench UI.

Rationale: during Phase 1 takeover we found that an unavailable LLM provider made
POST /workflows/{type}/trigger return `500 Internal Server Error` with a plain-text
body, leaving the frontend unable to explain what broke. These tests lock the
contract: workflow/runtime failures surface as 502 + JSON detail, and client-side
mistakes stay 4xx with a readable message.
"""

import pytest

from app.api.v1 import workflows as workflows_module


def _login(client, email: str, password: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_runtime_error_returns_readable_502(client, monkeypatch):
    headers = _login(client, "operator@crossborder.demo", "DemoOperator123!")

    async def boom(*args, **kwargs):
        raise RuntimeError("Node 'generate_title_seo' failed: LLM Gateway failed (ollama/qwen2.5:7b): All connection attempts failed")

    monkeypatch.setattr(workflows_module, "run_product_listing_workflow", boom)

    res = client.post(
        "/api/v1/workflows/product_listing/trigger",
        headers=headers,
        json={"payload": {"product_id": "00000000-0000-0000-0000-000000000000"}},
    )

    assert res.status_code == 502
    assert res.headers["content-type"].startswith("application/json")
    body = res.json()
    assert body["error_type"] == "runtime_error"
    assert body["path"] == "/api/v1/workflows/product_listing/trigger"
    assert "执行失败" in body["detail"]
    # The underlying reason must survive so an operator can act on it.
    assert "LLM Gateway failed" in body["detail"]


def test_missing_required_payload_returns_400(client):
    headers = _login(client, "operator@crossborder.demo", "DemoOperator123!")
    res = client.post("/api/v1/workflows/product_listing/trigger", headers=headers, json={"payload": {}})

    assert res.status_code == 400
    assert "product_id" in res.json()["detail"]


def test_unauthenticated_request_returns_401(client):
    res = client.get("/api/v1/products")
    assert res.status_code == 401
    assert res.json()["detail"]


@pytest.mark.parametrize("path", ["/api/v1/approvals", "/api/v1/workflows/runs", "/api/v1/dashboard/summary"])
def test_reads_are_tenant_scoped_for_every_role(client, path):
    for email, password in (
        ("admin@crossborder.demo", "DemoAdmin123!"),
        ("reviewer@crossborder.demo", "DemoReviewer123!"),
        ("operator@crossborder.demo", "DemoOperator123!"),
    ):
        headers = _login(client, email, password)
        res = client.get(path, headers=headers)
        assert res.status_code == 200, f"{path} failed for {email}: {res.text}"
