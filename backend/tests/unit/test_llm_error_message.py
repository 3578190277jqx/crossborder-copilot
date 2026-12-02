"""The gateway must never surface a failure message an operator cannot act on.

`str(httpx.ReadTimeout(""))` is the empty string, which used to render the whole failure as
`LLM Gateway failed (ollama/qwen2.5:7b): ` - no type, no cause, nothing to search for.
"""

from __future__ import annotations

import asyncio

import httpx
import pytest

from app.llm import gateway as gateway_module
from app.llm.gateway import describe_llm_failure


def test_empty_timeout_message_still_names_the_exception():
    text = describe_llm_failure(httpx.ReadTimeout(""), timeout_seconds=45, attempts=3)
    assert text.startswith("ReadTimeout")
    assert "45" in text
    assert "3" in text


def test_connect_error_says_where_to_look():
    text = describe_llm_failure(
        httpx.ConnectError("All connection attempts failed"), timeout_seconds=45, attempts=1
    )
    assert "ConnectError" in text
    assert "代理" in text
    assert "All connection attempts failed" in text


def test_plain_exception_keeps_its_message():
    assert describe_llm_failure(ValueError("boom"), timeout_seconds=45, attempts=1) == "ValueError: boom"


def test_message_less_exception_is_still_described():
    text = describe_llm_failure(RuntimeError(), timeout_seconds=45, attempts=1)
    assert "RuntimeError" in text
    assert "未携带" in text


def test_missing_exception_is_described():
    assert "未知错误" in describe_llm_failure(None, timeout_seconds=45, attempts=1)


def test_no_failure_message_is_ever_empty_or_a_bare_colon():
    for exc in (
        httpx.ReadTimeout(""),
        httpx.ConnectError("x"),
        httpx.ReadTimeout("timed out"),
        RuntimeError(),
        ValueError("boom"),
        None,
    ):
        text = describe_llm_failure(exc, timeout_seconds=45, attempts=2)
        assert text.strip(), f"{exc!r} produced an empty description"
        assert not text.rstrip().endswith(":"), f"{exc!r} produced a bare colon"


def test_gateway_names_the_failure_type_when_the_provider_times_out(monkeypatch, db_session):
    async def _timeout(**kwargs):  # noqa: ANN003, ANN202
        raise httpx.ReadTimeout("")

    monkeypatch.setattr(gateway_module, "call_ollama_chat", _timeout)
    monkeypatch.setattr(gateway_module.get_settings(), "llm_max_retries", 0)

    with pytest.raises(RuntimeError) as excinfo:
        asyncio.run(
            gateway_module.llm_gateway.chat(
                tenant_id="00000000-0000-0000-0000-000000000000",
                messages=[{"role": "user", "content": "hi"}],
                db=db_session,
            )
        )

    message = str(excinfo.value)
    assert message.startswith("LLM Gateway failed (ollama/")
    # The part after the colon is what the operator reads; it must not be empty.
    detail = message.split("): ", 1)[1]
    assert detail.strip()
    assert "ReadTimeout" in detail
