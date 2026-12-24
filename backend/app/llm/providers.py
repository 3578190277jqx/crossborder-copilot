"""Provider-specific HTTP adapters for Ollama, OpenAI, DeepSeek, Gemini, and OpenAI-Compatible APIs."""

import hashlib
import ipaddress
import json
import math
import re
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

# Hosts that mean "a model server next to this process", never "the public internet".
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "0.0.0.0", "host.docker.internal"})


def is_local_endpoint(base_url: str) -> bool:
    """True when `base_url` points at a loopback/private model server."""
    try:
        host = (httpx.URL(base_url).host or "").strip().lower()
    except Exception:  # noqa: BLE001 - an unparseable URL is not local
        return False
    if not host:
        return False
    if host in _LOCAL_HOSTS:
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private or ip.is_link_local


def model_http_client(
    base_url: str,
    timeout: float,
    *,
    provider: str = "openai_compatible",
) -> httpx.AsyncClient:
    """Build a client that avoids proxying local traffic and enforces outbound SSRF pinning.

    A system proxy - or a Clash-style TUN adapter that intercepts 127.0.0.1 - turns a
    perfectly healthy local Ollama into `502 Bad Gateway` on embeddings and a multi-second
    hang on chat, which then surfaces as an empty `ReadTimeout`. Loopback and private model
    endpoints therefore ignore proxy environment variables; cloud providers keep honouring
    them, because reaching them may legitimately require one.

    When no proxy env var is active (or the endpoint is local), `PinnedAsyncHTTPTransport`
    resolves DNS once and pins the socket to the validated IP. When a proxy env var IS active
    for a cloud endpoint, the hostname must pass `validate_model_base_url` AND belong to the
    explicit model outbound allowlist so SSRF cannot be smuggled through the proxy.
    """
    from app.core.config import get_settings
    from app.core.outbound_guard import (
        OutboundPolicyError,
        PinnedAsyncHTTPTransport,
        get_allowed_model_hosts,
        has_active_proxy_env,
        is_host_allowlisted,
    )
    from app.core.security import validate_model_base_url

    local = is_local_endpoint(base_url)
    trust_env = not local
    settings = get_settings()
    env = (settings.app_env or "development").strip().lower()
    allow_local = provider in ("ollama", "openai_compatible")
    allow_fake_ip = bool(settings.outbound_allow_fake_ip_proxy) or env in (
        "development",
        "dev",
        "test",
        "local",
    )
    allowed_hosts = get_allowed_model_hosts()

    if local or not has_active_proxy_env():
        transport = PinnedAsyncHTTPTransport(
            allow_http=True,
            allow_local=allow_local,
            allow_fake_ip_for_allowlisted=allow_fake_ip,
            allowed_hosts=allowed_hosts,
        )
        return httpx.AsyncClient(
            timeout=timeout,
            trust_env=trust_env,
            follow_redirects=False,
            transport=transport,
        )

    ok, reason = validate_model_base_url(provider, base_url)
    if not ok:
        raise OutboundPolicyError(reason)
    host = (httpx.URL(base_url).host or "").strip().lower()
    if not is_host_allowlisted(host, allowed_hosts):
        raise OutboundPolicyError(
            f"代理模式下仅允许访问白名单云端模型域名，拒绝 '{host}'"
        )
    return httpx.AsyncClient(
        timeout=timeout,
        trust_env=trust_env,
        follow_redirects=False,
    )


@dataclass
class LLMCallResult:
    content: str
    parsed_json: Any = None
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    provider: str = ""
    model: str = ""
    latency_ms: int = 0


def extract_json_payload(raw_text: str) -> Any:
    """Robustly extract JSON from model output (handles <think> tags and markdown fences)."""
    if not raw_text:
        raise ValueError("Empty LLM response")
    cleaned = re.sub(r"<think>.*?</think>", "", raw_text, flags=re.DOTALL).strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, re.IGNORECASE)
    if fence_match:
        cleaned = fence_match.group(1).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        # Try extracting outermost JSON object or array
        obj_start = cleaned.find("{")
        arr_start = cleaned.find("[")
        starts = [i for i in (obj_start, arr_start) if i != -1]
        if not starts:
            raise
        start = min(starts)
        end_brace = cleaned.rfind("}")
        end_bracket = cleaned.rfind("]")
        end = max(end_brace, end_bracket)
        if end > start:
            candidate = cleaned[start : end + 1]
            return json.loads(candidate)
        raise


def deterministic_ngram_embedding(text: str, dim: int = 256) -> list[float]:
    """Deterministic local char-ngram hashing vector for offline unit tests (never disguised as bge-m3)."""
    vec = [0.0] * dim
    normalized = " ".join((text or "").lower().split())
    if not normalized:
        return vec
    padded = f"^{normalized}$"
    for n in (2, 3, 4):
        for i in range(max(1, len(padded) - n + 1)):
            gram = padded[i : i + n]
            h = hashlib.blake2b(gram.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(h[:4], "little") % dim
            sign = 1.0 if (h[4] & 1) == 0 else -1.0
            vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [round(v / norm, 6) for v in vec]


async def call_ollama_chat(
    *,
    base_url: str,
    model: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    json_mode: bool = False,
    temperature: float = 0.2,
    timeout: float = 45.0,
) -> LLMCallResult:
    t0 = time.perf_counter()
    url = f"{base_url.rstrip('/')}/api/chat"
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "stream": False,
        "options": {"temperature": temperature},
    }
    if tools:
        payload["tools"] = tools
    if json_mode:
        payload["format"] = "json"

    async with model_http_client(base_url, timeout, provider="ollama") as client:
        resp = await client.post(url, json=payload)
        resp.raise_for_status()
        data = resp.json()

    msg = data.get("message", {})
    content = msg.get("content", "") or ""
    raw_tool_calls = msg.get("tool_calls") or []
    tool_calls = []
    for tc in raw_tool_calls:
        fn = tc.get("function", {})
        tool_calls.append({"name": fn.get("name", ""), "arguments": fn.get("arguments", {})})

    prompt_tokens = int(data.get("prompt_eval_count") or max(1, sum(len(str(m.get("content", ""))) for m in messages) // 4))
    completion_tokens = int(data.get("eval_count") or max(1, len(content) // 4))
    parsed = extract_json_payload(content) if (json_mode and content) else None
    return LLMCallResult(
        content=content,
        parsed_json=parsed,
        tool_calls=tool_calls,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=prompt_tokens + completion_tokens,
        provider="ollama",
        model=model,
        latency_ms=int((time.perf_counter() - t0) * 1000),
    )


async def call_openai_compatible_chat(
    *,
    provider: str,
    base_url: str,
    api_key: str,
    model: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    json_mode: bool = False,
    temperature: float = 0.2,
    timeout: float = 45.0,
) -> LLMCallResult:
    if not api_key and provider != "openai_compatible":
        raise ValueError(f"Missing API key for provider '{provider}'")

    t0 = time.perf_counter()
    url = f"{base_url.rstrip('/')}/chat/completions"
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
    }
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    if json_mode:
        payload["response_format"] = {"type": "json_object"}

    async with model_http_client(base_url, timeout, provider=provider) as client:
        resp = await client.post(url, headers=headers, json=payload)
        resp.raise_for_status()
        data = resp.json()

    choice = (data.get("choices") or [{}])[0]
    msg = choice.get("message", {})
    content = msg.get("content") or ""
    tool_calls = []
    for tc in msg.get("tool_calls") or []:
        fn = tc.get("function", {})
        args = fn.get("arguments", "{}")
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except json.JSONDecodeError:
                args = {"raw": args}
        tool_calls.append({"name": fn.get("name", ""), "arguments": args})

    usage = data.get("usage", {})
    prompt_tokens = int(usage.get("prompt_tokens") or 0)
    completion_tokens = int(usage.get("completion_tokens") or 0)
    total_tokens = int(usage.get("total_tokens") or (prompt_tokens + completion_tokens))
    parsed = extract_json_payload(content) if (json_mode and content) else None
    return LLMCallResult(
        content=content,
        parsed_json=parsed,
        tool_calls=tool_calls,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=total_tokens,
        provider=provider,
        model=model,
        latency_ms=int((time.perf_counter() - t0) * 1000),
    )


async def call_gemini_chat(
    *,
    api_key: str,
    model: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    json_mode: bool = False,
    temperature: float = 0.2,
    timeout: float = 45.0,
) -> LLMCallResult:
    if not api_key:
        raise ValueError("Missing API key for provider 'gemini'")

    t0 = time.perf_counter()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    system_parts: list[str] = []
    contents: list[dict[str, Any]] = []
    for m in messages:
        role = m.get("role", "user")
        text = str(m.get("content", ""))
        if role == "system":
            system_parts.append(text)
        else:
            gemini_role = "model" if role == "assistant" else "user"
            contents.append({"role": gemini_role, "parts": [{"text": text}]})

    payload: dict[str, Any] = {
        "contents": contents or [{"role": "user", "parts": [{"text": ""}]}],
        "generationConfig": {"temperature": temperature},
    }
    if system_parts:
        payload["systemInstruction"] = {"parts": [{"text": "\n".join(system_parts)}]}
    if json_mode:
        payload["generationConfig"]["responseMimeType"] = "application/json"
    if tools:
        decls = []
        for t in tools:
            fn = t.get("function", t)
            decls.append(
                {
                    "name": fn.get("name"),
                    "description": fn.get("description", ""),
                    "parameters": fn.get("parameters", {"type": "object", "properties": {}}),
                }
            )
        payload["tools"] = [{"functionDeclarations": decls}]

    # Gemini is a public endpoint on a fixed URL, so a system proxy is legitimate here.
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        resp = await client.post(url, params={"key": api_key}, json=payload)
        resp.raise_for_status()
        data = resp.json()

    cand = (data.get("candidates") or [{}])[0]
    parts = cand.get("content", {}).get("parts", [])
    text_parts: list[str] = []
    tool_calls: list[dict[str, Any]] = []
    for p in parts:
        if "text" in p:
            text_parts.append(p["text"])
        elif "functionCall" in p:
            fc = p["functionCall"]
            tool_calls.append({"name": fc.get("name", ""), "arguments": fc.get("args", {})})
    content = "\n".join(text_parts)
    usage = data.get("usageMetadata", {})
    prompt_tokens = int(usage.get("promptTokenCount") or 0)
    completion_tokens = int(usage.get("candidatesTokenCount") or 0)
    total_tokens = int(usage.get("totalTokenCount") or (prompt_tokens + completion_tokens))
    parsed = extract_json_payload(content) if (json_mode and content) else None
    return LLMCallResult(
        content=content,
        parsed_json=parsed,
        tool_calls=tool_calls,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=total_tokens,
        provider="gemini",
        model=model,
        latency_ms=int((time.perf_counter() - t0) * 1000),
    )


async def call_ollama_embed(
    *,
    base_url: str,
    model: str,
    texts: list[str],
    timeout: float = 45.0,
) -> list[list[float]]:
    url = f"{base_url.rstrip('/')}/api/embed"
    async with model_http_client(base_url, timeout, provider="ollama") as client:
        resp = await client.post(url, json={"model": model, "input": texts})
        if resp.status_code == 404:
            # Fallback for older Ollama endpoints
            vectors: list[list[float]] = []
            for txt in texts:
                r2 = await client.post(
                    f"{base_url.rstrip('/')}/api/embeddings",
                    json={"model": model, "prompt": txt},
                )
                r2.raise_for_status()
                vectors.append(r2.json()["embedding"])
            return vectors
        resp.raise_for_status()
        data = resp.json()
        return data["embeddings"]


async def call_openai_embed(
    *,
    base_url: str,
    api_key: str,
    model: str,
    texts: list[str],
    timeout: float = 45.0,
    provider: str = "openai",
) -> list[list[float]]:
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    async with model_http_client(base_url, timeout, provider=provider) as client:
        resp = await client.post(
            f"{base_url.rstrip('/')}/embeddings",
            headers=headers,
            json={"model": model, "input": texts},
        )
        resp.raise_for_status()
        data = resp.json()
        items = sorted(data["data"], key=lambda x: x["index"])
        return [item["embedding"] for item in items]


async def call_gemini_embed(
    *,
    api_key: str,
    model: str,
    texts: list[str],
    timeout: float = 45.0,
) -> list[list[float]]:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:embedContent"
    vectors: list[list[float]] = []
    # Fixed public URL: keep honouring the system proxy.
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        for txt in texts:
            resp = await client.post(
                url,
                params={"key": api_key},
                json={"content": {"parts": [{"text": txt}]}},
            )
            resp.raise_for_status()
            vectors.append(resp.json()["embedding"]["values"])
    return vectors
