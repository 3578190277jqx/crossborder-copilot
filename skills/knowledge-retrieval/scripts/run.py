"""Deterministic RAG retrieval skill script."""

from typing import Any

from app.services.rag_service import retrieve_knowledge


async def run(payload: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    hits = await retrieve_knowledge(
        context["db"],
        tenant_id=context["tenant_id"],
        shop_id=context.get("shop_id"),
        query=payload["query"],
        doc_category=payload.get("doc_category") or None,
        top_k=int(payload.get("top_k", 4)),
        override_embed_provider=context.get("override_embed_provider"),
    )
    return {"hits": hits, "hit_count": len(hits)}
