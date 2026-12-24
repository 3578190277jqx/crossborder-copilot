"""Unified LLM Gateway with retries, timeout, token/cost logging, structured output, and LangChain adapter."""

import asyncio
import json
from typing import Any, TypeVar

import httpx

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.security import decrypt_secret
from app.llm.pricing import calculate_llm_cost_usd
from app.llm.providers import (
    LLMCallResult,
    call_gemini_chat,
    call_gemini_embed,
    call_ollama_chat,
    call_ollama_embed,
    call_openai_compatible_chat,
    call_openai_embed,
    deterministic_ngram_embedding,
    extract_json_payload,
)
from app.models.observability import LlmCallLog
from app.models.tenant import ModelProviderConfig

T = TypeVar("T", bound=BaseModel)


def describe_llm_failure(
    exc: BaseException | None,
    *,
    timeout_seconds: float,
    attempts: int,
) -> str:
    """Render an LLM failure an operator can act on.

    `str(httpx.ReadTimeout())` is the empty string, so the obvious
    `f"...: {last_err}"` renders as `LLM Gateway failed (ollama/qwen2.5:7b): ` with nothing
    after the colon - no exception type, no cause, nothing to search for. Always name the
    type, and translate the two failures that actually occur into plain language.
    """
    if exc is None:
        return "未知错误：调用结束但没有捕获到任何异常"
    name = type(exc).__name__
    message = str(exc).strip()
    suffix = f"（共尝试 {attempts} 次）" if attempts > 1 else ""

    if isinstance(exc, httpx.TimeoutException):
        detail = f"模型服务超过 {timeout_seconds:g}s 未返回"
        return f"{name}: {detail}" + (f"（{message}）" if message else "") + suffix
    if isinstance(exc, httpx.ConnectError):
        detail = "连不上模型服务端点，请确认服务已启动、端口正确、且没有被代理拦截"
        return f"{name}: {detail}" + (f"（{message}）" if message else "") + suffix
    if message:
        return f"{name}: {message}{suffix}"
    return f"{name}: 异常未携带任何消息{suffix}"


class UnifiedLLMGateway:
    """Centralized gateway for chat, structured output, tool calling, and embeddings."""

    def _resolve_chat_target(
        self,
        db: Session | None,
        tenant_id: str,
        override_provider: str | None = None,
        override_model: str | None = None,
    ) -> dict[str, str]:
        settings = get_settings()
        provider = override_provider or settings.default_llm_provider
        model = override_model or settings.default_llm_model
        base_url = settings.ollama_base_url
        api_key = ""

        if db is not None and not override_provider:
            active_cfg = db.scalar(
                select(ModelProviderConfig).where(
                    ModelProviderConfig.tenant_id == tenant_id,
                    ModelProviderConfig.is_active_chat.is_(True),
                )
            )
            if active_cfg:
                provider = active_cfg.provider
                model = override_model or active_cfg.model_name
                base_url = active_cfg.base_url or base_url
                api_key = decrypt_secret(active_cfg.encrypted_api_key)

        # Fill provider defaults from settings if DB entry lacks keys/URLs
        if provider == "ollama":
            base_url = base_url or settings.ollama_base_url
        elif provider == "openai":
            base_url = base_url or settings.openai_base_url
            api_key = api_key or settings.openai_api_key
        elif provider == "deepseek":
            base_url = base_url or settings.deepseek_base_url
            api_key = api_key or settings.deepseek_api_key
        elif provider == "gemini":
            api_key = api_key or settings.gemini_api_key
        elif provider == "openai_compatible":
            base_url = base_url or settings.openai_compat_base_url
            api_key = api_key or settings.openai_compat_api_key

        return {
            "provider": provider,
            "model": model,
            "base_url": base_url,
            "api_key": api_key,
        }

    def _resolve_embedding_target(self, db: Session | None, tenant_id: str) -> dict[str, str]:
        settings = get_settings()
        provider = settings.default_embedding_provider
        model = settings.default_embedding_model
        base_url = settings.ollama_base_url
        api_key = ""

        if db is not None:
            active_cfg = db.scalar(
                select(ModelProviderConfig).where(
                    ModelProviderConfig.tenant_id == tenant_id,
                    ModelProviderConfig.is_active_embedding.is_(True),
                )
            )
            if active_cfg:
                provider = active_cfg.provider
                model = active_cfg.embedding_model or active_cfg.model_name
                base_url = active_cfg.base_url or base_url
                api_key = decrypt_secret(active_cfg.encrypted_api_key)

        if provider == "ollama":
            base_url = base_url or settings.ollama_base_url
        elif provider == "openai":
            base_url = base_url or settings.openai_base_url
            api_key = api_key or settings.openai_api_key
        elif provider == "gemini":
            api_key = api_key or settings.gemini_api_key

        return {"provider": provider, "model": model, "base_url": base_url, "api_key": api_key}

    def _record_log(
        self,
        *,
        tenant_id: str,
        trace_id: str | None,
        provider: str,
        model: str,
        call_type: str,
        prompt_tokens: int,
        completion_tokens: int,
        total_tokens: int,
        cost_usd: float,
        latency_ms: int,
        status: str,
        error_message: str = "",
        db: Session | None = None,
    ) -> None:
        own_session = db is None
        session = db or SessionLocal()
        try:
            log = LlmCallLog(
                tenant_id=tenant_id,
                trace_id=trace_id,
                provider=provider,
                model=model,
                call_type=call_type,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                cost_usd=cost_usd,
                latency_ms=latency_ms,
                status=status,
                error_message=error_message[:1000],
            )
            session.add(log)
            session.commit()
        finally:
            if own_session:
                session.close()

    async def chat(
        self,
        *,
        tenant_id: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        json_mode: bool = False,
        temperature: float = 0.2,
        trace_id: str | None = None,
        call_type: str = "chat",
        override_provider: str | None = None,
        override_model: str | None = None,
        db: Session | None = None,
    ) -> LLMCallResult:
        settings = get_settings()
        target = self._resolve_chat_target(db, tenant_id, override_provider, override_model)
        provider = target["provider"]
        model = target["model"]
        base_url = target["base_url"]
        api_key = target["api_key"]

        if provider != "gemini" and base_url:
            from app.core.outbound_guard import OutboundPolicyError
            from app.core.security import validate_model_base_url

            ok_url, url_reason = validate_model_base_url(provider, base_url)
            if not ok_url:
                self._record_log(
                    tenant_id=tenant_id,
                    trace_id=trace_id,
                    provider=provider,
                    model=model,
                    call_type=call_type,
                    prompt_tokens=0,
                    completion_tokens=0,
                    total_tokens=0,
                    cost_usd=0.0,
                    latency_ms=0,
                    status="failed",
                    error_message=url_reason,
                    db=db,
                )
                raise OutboundPolicyError(f"LLM endpoint blocked ({provider}): {url_reason}")

        last_err: Exception | None = None
        for attempt in range(settings.llm_max_retries + 1):
            try:
                if provider == "ollama":
                    res = await call_ollama_chat(
                        base_url=base_url,
                        model=model,
                        messages=messages,
                        tools=tools,
                        json_mode=json_mode,
                        temperature=temperature,
                        timeout=settings.llm_timeout_seconds,
                    )
                elif provider in ("openai", "deepseek", "openai_compatible"):
                    res = await call_openai_compatible_chat(
                        provider=provider,
                        base_url=base_url,
                        api_key=api_key,
                        model=model,
                        messages=messages,
                        tools=tools,
                        json_mode=json_mode,
                        temperature=temperature,
                        timeout=settings.llm_timeout_seconds,
                    )
                elif provider == "gemini":
                    res = await call_gemini_chat(
                        api_key=api_key,
                        model=model,
                        messages=messages,
                        tools=tools,
                        json_mode=json_mode,
                        temperature=temperature,
                        timeout=settings.llm_timeout_seconds,
                    )
                else:
                    raise ValueError(f"Unsupported LLM provider: {provider}")

                cost = calculate_llm_cost_usd(provider, model, res.prompt_tokens, res.completion_tokens)
                self._record_log(
                    tenant_id=tenant_id,
                    trace_id=trace_id,
                    provider=provider,
                    model=model,
                    call_type=call_type,
                    prompt_tokens=res.prompt_tokens,
                    completion_tokens=res.completion_tokens,
                    total_tokens=res.total_tokens,
                    cost_usd=cost,
                    latency_ms=res.latency_ms,
                    status="success",
                    db=db,
                )
                return res
            except Exception as exc:
                from app.core.outbound_guard import OutboundPolicyError

                last_err = exc
                if isinstance(exc, OutboundPolicyError):
                    break
                if attempt < settings.llm_max_retries:
                    await asyncio.sleep(0.5 * (2**attempt))

        attempts = settings.llm_max_retries + 1
        failure = describe_llm_failure(
            last_err,
            timeout_seconds=settings.llm_timeout_seconds,
            attempts=attempts,
        )
        self._record_log(
            tenant_id=tenant_id,
            trace_id=trace_id,
            provider=provider,
            model=model,
            call_type=call_type,
            prompt_tokens=0,
            completion_tokens=0,
            total_tokens=0,
            cost_usd=0.0,
            latency_ms=0,
            status="failed",
            error_message=failure,
            db=db,
        )
        raise RuntimeError(f"LLM Gateway failed ({provider}/{model}): {failure}") from last_err

    async def structured_output(
        self,
        *,
        tenant_id: str,
        messages: list[dict[str, Any]],
        schema_model: type[T],
        trace_id: str | None = None,
        temperature: float = 0.15,
        db: Session | None = None,
    ) -> tuple[T, LLMCallResult]:
        schema_hint = json.dumps(schema_model.model_json_schema(), ensure_ascii=False)
        augmented = list(messages)
        augmented.append(
            {
                "role": "system",
                "content": (
                    "Respond ONLY with valid JSON matching this JSON Schema (no markdown commentary):\n"
                    f"{schema_hint}"
                ),
            }
        )
        res = await self.chat(
            tenant_id=tenant_id,
            messages=augmented,
            json_mode=True,
            temperature=temperature,
            trace_id=trace_id,
            call_type="structured",
            db=db,
        )
        raw_obj = res.parsed_json if res.parsed_json is not None else extract_json_payload(res.content)
        try:
            validated = schema_model.model_validate(raw_obj)
            return validated, res
        except Exception as exc:
            # Repair pass once
            repair_messages = augmented + [
                {"role": "assistant", "content": res.content},
                {
                    "role": "user",
                    "content": f"The JSON failed validation with error: {exc}. Return fixed valid JSON only.",
                },
            ]
            res2 = await self.chat(
                tenant_id=tenant_id,
                messages=repair_messages,
                json_mode=True,
                temperature=0.0,
                trace_id=trace_id,
                call_type="structured",
                db=db,
            )
            raw_obj2 = res2.parsed_json if res2.parsed_json is not None else extract_json_payload(res2.content)
            return schema_model.model_validate(raw_obj2), res2

    async def embed_texts(
        self,
        *,
        tenant_id: str,
        texts: list[str],
        trace_id: str | None = None,
        override_provider: str | None = None,
        override_model: str | None = None,
        db: Session | None = None,
    ) -> tuple[list[list[float]], str]:
        if not texts:
            return [], "none"
        target = self._resolve_embedding_target(db, tenant_id)
        provider = override_provider or target["provider"]
        model = override_model or target["model"]
        base_url = target["base_url"]
        api_key = target["api_key"]
        settings = get_settings()

        if provider == "local_ngram":
            return [deterministic_ngram_embedding(t) for t in texts], "local_ngram:256"

        if provider != "gemini" and base_url:
            from app.core.outbound_guard import OutboundPolicyError
            from app.core.security import validate_model_base_url

            ok_url, url_reason = validate_model_base_url(provider, base_url)
            if not ok_url:
                self._record_log(
                    tenant_id=tenant_id,
                    trace_id=trace_id,
                    provider=provider,
                    model=model,
                    call_type="embedding",
                    prompt_tokens=0,
                    completion_tokens=0,
                    total_tokens=0,
                    cost_usd=0.0,
                    latency_ms=0,
                    status="failed",
                    error_message=url_reason,
                    db=db,
                )
                raise OutboundPolicyError(f"Embedding endpoint blocked ({provider}): {url_reason}")

        try:
            if provider == "ollama":
                vecs = await call_ollama_embed(
                    base_url=base_url, model=model, texts=texts, timeout=settings.llm_timeout_seconds
                )
            elif provider in ("openai", "openai_compatible"):
                vecs = await call_openai_embed(
                    provider=provider,
                    base_url=base_url,
                    api_key=api_key,
                    model=model,
                    texts=texts,
                    timeout=settings.llm_timeout_seconds,
                )
            elif provider == "gemini":
                vecs = await call_gemini_embed(
                    api_key=api_key, model=model, texts=texts, timeout=settings.llm_timeout_seconds
                )
            else:
                raise ValueError(f"Unsupported embedding provider: {provider}")

            est_tokens = sum(max(1, len(t) // 4) for t in texts)
            cost = calculate_llm_cost_usd(provider, model, est_tokens, 0)
            self._record_log(
                tenant_id=tenant_id,
                trace_id=trace_id,
                provider=provider,
                model=model,
                call_type="embedding",
                prompt_tokens=est_tokens,
                completion_tokens=0,
                total_tokens=est_tokens,
                cost_usd=cost,
                latency_ms=0,
                status="success",
                db=db,
            )
            return vecs, model
        except Exception as exc:
            self._record_log(
                tenant_id=tenant_id,
                trace_id=trace_id,
                provider=provider,
                model=model,
                call_type="embedding",
                prompt_tokens=0,
                completion_tokens=0,
                total_tokens=0,
                cost_usd=0.0,
                latency_ms=0,
                status="failed",
                error_message=str(exc),
                db=db,
            )
            raise RuntimeError(f"Embedding provider '{provider}/{model}' failed: {exc}") from exc

    async def test_connection(
        self,
        *,
        provider: str,
        model: str,
        base_url: str,
        api_key: str,
        embedding_model: str = "",
    ) -> dict[str, Any]:
        """Real live probe against provider endpoint. Never fakes success."""
        if provider != "gemini" and base_url:
            from app.core.security import validate_model_base_url

            ok_url, url_reason = validate_model_base_url(provider, base_url)
            if not ok_url:
                return {"ok": False, "provider": provider, "model": model, "error": url_reason}
        try:
            if provider == "ollama":
                res = await call_ollama_chat(
                    base_url=base_url or get_settings().ollama_base_url,
                    model=model,
                    messages=[{"role": "user", "content": "Reply with OK"}],
                    timeout=15.0,
                )
                emb_ok = True
                if embedding_model:
                    vecs = await call_ollama_embed(
                        base_url=base_url or get_settings().ollama_base_url,
                        model=embedding_model,
                        texts=["connectivity probe"],
                        timeout=15.0,
                    )
                    emb_ok = len(vecs) == 1 and len(vecs[0]) > 0
                return {
                    "ok": True,
                    "provider": provider,
                    "model": model,
                    "latency_ms": res.latency_ms,
                    "embedding_ok": emb_ok,
                    "sample_reply": res.content[:80],
                }
            if provider in ("openai", "deepseek", "openai_compatible"):
                res = await call_openai_compatible_chat(
                    provider=provider,
                    base_url=base_url,
                    api_key=api_key,
                    model=model,
                    messages=[{"role": "user", "content": "Reply with OK"}],
                    timeout=15.0,
                )
                return {
                    "ok": True,
                    "provider": provider,
                    "model": model,
                    "latency_ms": res.latency_ms,
                    "sample_reply": res.content[:80],
                }
            if provider == "gemini":
                res = await call_gemini_chat(
                    api_key=api_key,
                    model=model,
                    messages=[{"role": "user", "content": "Reply with OK"}],
                    timeout=15.0,
                )
                return {
                    "ok": True,
                    "provider": provider,
                    "model": model,
                    "latency_ms": res.latency_ms,
                    "sample_reply": res.content[:80],
                }
            return {"ok": False, "error": f"Unknown provider {provider}"}
        except Exception as exc:
            return {"ok": False, "provider": provider, "model": model, "error": str(exc)}


class GatewayChatModel(BaseChatModel):
    """LangChain BaseChatModel wrapper delegating calls to UnifiedLLMGateway."""

    tenant_id: str
    trace_id: str | None = None
    override_provider: str | None = None
    override_model: str | None = None

    @property
    def _llm_type(self) -> str:
        return "unified_llm_gateway"

    def _convert_messages(self, messages: list[BaseMessage]) -> list[dict[str, Any]]:
        converted = []
        for m in messages:
            if isinstance(m, SystemMessage):
                role = "system"
            elif isinstance(m, AIMessage):
                role = "assistant"
            else:
                role = "user"
            converted.append({"role": role, "content": m.content})
        return converted

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        res = asyncio.run(
            llm_gateway.chat(
                tenant_id=self.tenant_id,
                messages=self._convert_messages(messages),
                trace_id=self.trace_id,
                override_provider=self.override_provider,
                override_model=self.override_model,
            )
        )
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=res.content))])

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        res = await llm_gateway.chat(
            tenant_id=self.tenant_id,
            messages=self._convert_messages(messages),
            trace_id=self.trace_id,
            override_provider=self.override_provider,
            override_model=self.override_model,
        )
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=res.content))])


llm_gateway = UnifiedLLMGateway()
