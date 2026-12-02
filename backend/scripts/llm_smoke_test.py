"""Check the configured LLM provider end to end, without starting the API.

    .\\.venv\\Scripts\\python.exe -X utf8 scripts/llm_smoke_test.py

Prints which provider/model/base URL the settings resolve to, then makes one short and one
business-shaped chat call, plus one embedding. Failures are reported with the exception type
and a readable cause, which is the whole point: a bare `LLM Gateway failed (...): ` tells an
operator nothing.
"""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings
from app.llm.gateway import llm_gateway
from app.llm.providers import is_local_endpoint

TENANT_ID = "d901698b-d45e-4706-8ae8-e0d0aec73edc"


async def _chat(label: str, prompt: str) -> bool:
    started = time.perf_counter()
    try:
        res = await llm_gateway.chat(
            tenant_id=TENANT_ID,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.2,
        )
        elapsed = time.perf_counter() - started
        print(f"  {label}: OK {elapsed:.2f}s | tokens {res.prompt_tokens}->{res.completion_tokens}")
        print(f"    {res.content[:100]!r}")
        return True
    except Exception as exc:  # noqa: BLE001 - this is a diagnostic
        elapsed = time.perf_counter() - started
        print(f"  {label}: FAILED after {elapsed:.2f}s | {type(exc).__name__}: {exc}")
        return False


async def main() -> int:
    settings = get_settings()
    local = is_local_endpoint(settings.ollama_base_url)
    print("settings")
    print(f"  provider={settings.default_llm_provider} model={settings.default_llm_model}")
    print(f"  ollama_base_url={settings.ollama_base_url} (local={local}, proxy bypassed={local})")
    print(f"  timeout={settings.llm_timeout_seconds:g}s retries={settings.llm_max_retries}")
    print()

    ok = True
    print("chat")
    ok &= await _chat("short", "Reply with exactly: pong")
    ok &= await _chat("business", "用一句中文说明跨境电商上架前要校验哪些字段。")

    print("\nembedding")
    started = time.perf_counter()
    try:
        vectors, _model = await llm_gateway.embed_texts(
            tenant_id=TENANT_ID,
            texts=["portable espresso maker", "noise cancelling headphones"],
        )
        print(f"  OK {time.perf_counter() - started:.2f}s | {len(vectors)} vectors of dim {len(vectors[0])}")
    except Exception as exc:  # noqa: BLE001
        print(f"  FAILED {time.perf_counter() - started:.2f}s | {type(exc).__name__}: {exc}")
        ok = False

    print("\nRESULT:", "all checks passed" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
