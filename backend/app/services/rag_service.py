"""Tenant-isolated RAG Knowledge Base service: document parsing, chunking, embedding, hybrid search, citations."""

import hashlib
import io
import math
import re
from typing import Any

import numpy as np
from pypdf import PdfReader
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.llm.gateway import llm_gateway
from app.models.knowledge import KnowledgeBase, KnowledgeChunk, KnowledgeDocument


def extract_text_from_bytes(file_bytes: bytes, filename: str) -> tuple[str, str]:
    lower = filename.lower()
    if lower.endswith(".pdf"):
        reader = PdfReader(io.BytesIO(file_bytes))
        pages = [page.extract_text() or "" for page in reader.pages]
        return "\n\n".join(pages), "pdf"
    if lower.endswith(".md"):
        return file_bytes.decode("utf-8-sig", errors="replace"), "md"
    if lower.endswith(".csv"):
        return file_bytes.decode("utf-8-sig", errors="replace"), "csv"
    return file_bytes.decode("utf-8-sig", errors="replace"), "txt"


def clean_text(raw: str) -> str:
    text = (raw or "").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def chunk_text(text: str, chunk_size: int = 550, overlap: int = 80) -> list[str]:
    cleaned = clean_text(text)
    if not cleaned:
        return []
    paragraphs = [p.strip() for p in cleaned.split("\n\n") if p.strip()]
    chunks: list[str] = []
    buf = ""
    for para in paragraphs:
        if len(buf) + len(para) + 2 <= chunk_size:
            buf = f"{buf}\n\n{para}".strip() if buf else para
        else:
            if buf:
                chunks.append(buf)
                tail = buf[-overlap:] if overlap > 0 and len(buf) > overlap else ""
                buf = f"{tail}\n{para}".strip() if tail else para
            else:
                # Paragraph exceeds chunk_size; slice with overlap
                start = 0
                while start < len(para):
                    end = min(len(para), start + chunk_size)
                    chunks.append(para[start:end])
                    if end >= len(para):
                        break
                    start = max(start + 1, end - overlap)
                buf = ""
    if buf:
        chunks.append(buf)
    return chunks


def _tokenize_for_lexical(text: str) -> set[str]:
    # Supports both English words and CJK character bigrams
    lower = (text or "").lower()
    words = set(re.findall(r"[a-z0-9]{2,}", lower))
    cjk = re.findall(r"[\u4e00-\u9fff]+", lower)
    for seg in cjk:
        if len(seg) == 1:
            words.add(seg)
        for i in range(len(seg) - 1):
            words.add(seg[i : i + 2])
    return words


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    va = np.asarray(a, dtype=np.float32)
    vb = np.asarray(b, dtype=np.float32)
    denom = float(np.linalg.norm(va) * np.linalg.norm(vb))
    if denom <= 1e-9 or math.isnan(denom):
        return 0.0
    return float(np.dot(va, vb) / denom)


async def ingest_document(
    db: Session,
    *,
    tenant_id: str,
    kb_id: str,
    title: str,
    filename: str,
    file_bytes: bytes,
    doc_category: str = "faq",
    language: str = "multi",
    shop_id: str | None = None,
    data_origin: str = "simulated",
    override_embed_provider: str | None = None,
) -> KnowledgeDocument:
    kb = db.scalar(select(KnowledgeBase).where(KnowledgeBase.id == kb_id, KnowledgeBase.tenant_id == tenant_id))
    if kb is None:
        raise ValueError("KnowledgeBase not found in tenant")

    raw_text, file_type = extract_text_from_bytes(file_bytes, filename)
    cleaned = clean_text(raw_text)
    if not cleaned:
        raise ValueError("Uploaded document contains no extractable text")

    content_hash = hashlib.sha256(cleaned.encode("utf-8")).hexdigest()
    chunks = chunk_text(cleaned)
    vectors, model_used = await llm_gateway.embed_texts(
        tenant_id=tenant_id,
        texts=chunks,
        override_provider=override_embed_provider,
        db=db,
    )

    doc = KnowledgeDocument(
        tenant_id=tenant_id,
        shop_id=shop_id or kb.shop_id,
        kb_id=kb.id,
        title=title,
        file_name=filename,
        file_type=file_type,
        doc_category=doc_category,
        language=language,
        content_hash=content_hash,
        chunk_count=len(chunks),
        status="indexed",
        data_origin=data_origin,
        metadata_json={"embedding_model": model_used},
    )
    db.add(doc)
    db.flush()

    for idx, (chunk_str, vec) in enumerate(zip(chunks, vectors)):
        db.add(
            KnowledgeChunk(
                tenant_id=tenant_id,
                shop_id=doc.shop_id,
                kb_id=kb.id,
                document_id=doc.id,
                chunk_index=idx,
                content=chunk_str,
                embedding_model=model_used,
                embedding=vec,
                metadata_json={
                    "doc_title": title,
                    "doc_category": doc_category,
                    "file_name": filename,
                },
            )
        )
    db.commit()
    db.refresh(doc)
    return doc


async def retrieve_knowledge(
    db: Session,
    *,
    tenant_id: str,
    query: str,
    shop_id: str | None = None,
    kb_id: str | None = None,
    doc_category: str | None = None,
    top_k: int = 4,
    override_embed_provider: str | None = None,
) -> list[dict[str, Any]]:
    """Strict tenant-isolated hybrid vector + lexical search."""
    stmt = (
        select(KnowledgeChunk, KnowledgeDocument)
        .join(KnowledgeDocument, KnowledgeChunk.document_id == KnowledgeDocument.id)
        .where(KnowledgeChunk.tenant_id == tenant_id)
    )
    if shop_id:
        stmt = stmt.where((KnowledgeChunk.shop_id == shop_id) | (KnowledgeChunk.shop_id.is_(None)))
    if kb_id:
        stmt = stmt.where(KnowledgeChunk.kb_id == kb_id)
    if doc_category:
        stmt = stmt.where(KnowledgeDocument.doc_category == doc_category)

    rows = db.execute(stmt).all()
    if not rows:
        return []

    query_tokens = _tokenize_for_lexical(query)
    try:
        query_vecs, embed_model = await llm_gateway.embed_texts(
            tenant_id=tenant_id,
            texts=[query],
            override_provider=override_embed_provider,
            db=db,
        )
        query_vec = query_vecs[0]
    except Exception:
        query_vec = []
        embed_model = "lexical_only"

    scored: list[dict[str, Any]] = []
    for chunk, doc in rows:
        vec_sim = 0.0
        if query_vec and chunk.embedding and len(chunk.embedding) == len(query_vec):
            vec_sim = max(0.0, _cosine_similarity(query_vec, chunk.embedding))

        chunk_tokens = _tokenize_for_lexical(chunk.content + " " + doc.title)
        lex_sim = (len(query_tokens & chunk_tokens) / max(1, len(query_tokens))) if query_tokens else 0.0
        hybrid_score = round(0.75 * vec_sim + 0.25 * lex_sim, 4) if vec_sim > 0 else round(lex_sim, 4)

        scored.append(
            {
                "chunk_id": chunk.id,
                "document_id": doc.id,
                "doc_title": doc.title,
                "doc_category": doc.doc_category,
                "file_name": doc.file_name,
                "chunk_index": chunk.chunk_index,
                "citation_tag": f"[source:{doc.title}#chunk-{chunk.chunk_index}]",
                "score": hybrid_score,
                "vector_score": round(vec_sim, 4),
                "lexical_score": round(lex_sim, 4),
                "embedding_model": embed_model,
                "content": chunk.content,
            }
        )

    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored[:top_k]
