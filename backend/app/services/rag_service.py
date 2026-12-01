"""Tenant-isolated RAG Knowledge Base service: document parsing, chunking, embedding, hybrid search, citations."""

import hashlib
import io
import math
import re
from datetime import UTC, datetime
from typing import Any

import numpy as np
from pypdf import PdfReader
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.llm.gateway import llm_gateway
from app.models.knowledge import KnowledgeBase, KnowledgeChunk, KnowledgeDocument

RERANK_CANDIDATE_K = 12
_EVIDENCE_WORD = re.compile(r"[a-z0-9]+(?:[-_.][a-z0-9]+)*")


def rerank_retrieved_candidates(query: str, candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rescore scoped candidates using literal identifiers and ordered word pairs."""
    words = _EVIDENCE_WORD.findall(query.casefold())
    phrases = set(zip(words, words[1:]))
    identifiers = {word for word in words if any(char.isdigit() for char in word) and any(char.isalpha() for char in word)}

    reranked = []
    for candidate in candidates:
        evidence = _EVIDENCE_WORD.findall(candidate["content"].casefold())
        identifier_coverage = len(identifiers.intersection(evidence)) / max(1, len(identifiers))
        phrase_coverage = len(phrases.intersection(zip(evidence, evidence[1:]))) / max(1, len(phrases))
        score = candidate["score"] + 0.16 * identifier_coverage + 0.12 * phrase_coverage
        reranked.append({**candidate, "rerank_score": round(score, 4)})
    return sorted(reranked, key=lambda candidate: candidate["rerank_score"], reverse=True)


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


def _split_sentences(para: str) -> list[str]:
    """Split a paragraph into sentences, keeping the terminator with the sentence."""
    parts = re.split(r"(?<=[。！？!?.])\s*", para)
    return [p.strip() for p in parts if p.strip()]


def chunk_text(text: str, chunk_size: int = 550, overlap: int = 80, breadcrumb: str = "") -> list[str]:
    """Chunk on paragraph/sentence boundaries, never mid-word.

    The previous implementation sliced oversized paragraphs by character offset and then
    prefixed the next chunk with the last `overlap` characters of the previous one. That
    produced chunks starting with broken words (e.g. "cement or prepaid return label...")
    which both hurt retrieval and looked broken in citations.

    Oversized paragraphs are now split on sentence boundaries, and the overlap is the
    trailing sentences (never a partial token). When `breadcrumb` is given (document title
    and section heading), it is prepended to every chunk so an isolated chunk still carries
    the context needed to be retrievable.
    """
    cleaned = clean_text(text)
    if not cleaned:
        return []

    pieces: list[str] = []
    for para in [p.strip() for p in cleaned.split("\n\n") if p.strip()]:
        if len(para) <= chunk_size:
            pieces.append(para)
            continue
        # Paragraph larger than the budget: accumulate sentences up to chunk_size.
        buf = ""
        for sent in _split_sentences(para):
            if not buf:
                buf = sent
            elif len(buf) + len(sent) + 1 <= chunk_size:
                buf = f"{buf} {sent}"
            else:
                pieces.append(buf)
                buf = sent
            # A single sentence can still exceed the budget: hard-slice it, but mark it
            # with an ellipsis so the next chunk cannot start with a phantom word.
            while len(buf) > chunk_size:
                pieces.append(buf[:chunk_size])
                buf = "…" + buf[chunk_size:]
        if buf:
            pieces.append(buf)

    chunks: list[str] = []
    buf = ""
    for piece in pieces:
        if not buf:
            buf = piece
        elif len(buf) + len(piece) + 2 <= chunk_size:
            buf = f"{buf}\n\n{piece}"
        else:
            chunks.append(buf)
            # Sentence-level overlap: reuse the trailing sentence(s), not raw characters.
            tail_parts: list[str] = []
            acc = 0
            for sent in reversed(_split_sentences(buf.replace("\n\n", " "))):
                if acc + len(sent) > overlap:
                    break
                tail_parts.insert(0, sent)
                acc += len(sent)
            tail = " ".join(tail_parts)
            buf = f"{tail}\n\n{piece}" if tail else piece
    if buf:
        chunks.append(buf)

    if breadcrumb:
        prefix = breadcrumb.strip()
        chunks = [f"[{prefix}]\n{c}" for c in chunks]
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


def _tokenize_counts(text: str) -> dict[str, int]:
    """Token -> term frequency, using the same tokenizer as the lexical channel."""
    lower = (text or "").lower()
    counts: dict[str, int] = {}
    for w in re.findall(r"[a-z0-9]{2,}", lower):
        counts[w] = counts.get(w, 0) + 1
    for seg in re.findall(r"[\u4e00-\u9fff]+", lower):
        if len(seg) == 1:
            counts[seg] = counts.get(seg, 0) + 1
        for i in range(len(seg) - 1):
            bg = seg[i : i + 2]
            counts[bg] = counts.get(bg, 0) + 1
    return counts


def _bm25_scores(
    query_tokens: list[str],
    docs_counts: list[dict[str, int]],
    k1: float = 1.2,
    b: float = 0.75,
) -> list[float]:
    """Real Okapi BM25 over the candidate set.

    The previous lexical channel was plain query-term coverage
    (`|intersection| / |query|`), which gives every term the same weight and ignores both
    document length and term rarity — so a chunk repeating "the" scored as well as one
    containing "refund". BM25 fixes both: IDF downweights ubiquitous terms, and the length
    normalisation stops long chunks from winning by sheer size.
    """
    n_docs = len(docs_counts)
    if n_docs == 0 or not query_tokens:
        return [0.0] * n_docs

    doc_lengths = [sum(c.values()) for c in docs_counts]
    avgdl = (sum(doc_lengths) / n_docs) or 1.0

    df: dict[str, int] = {}
    for counts in docs_counts:
        for tok in counts:
            df[tok] = df.get(tok, 0) + 1

    unique_q = list(dict.fromkeys(query_tokens))
    scores: list[float] = []
    for counts, dl in zip(docs_counts, doc_lengths):
        score = 0.0
        for tok in unique_q:
            tf = counts.get(tok, 0)
            if tf == 0:
                continue
            df_tok = df.get(tok, 0)
            idf = math.log(1.0 + (n_docs - df_tok + 0.5) / (df_tok + 0.5))
            denom = tf + k1 * (1.0 - b + b * (dl / avgdl))
            score += idf * (tf * (k1 + 1.0)) / (denom or 1.0)
        scores.append(score)
    return scores


def _minmax(values: list[float]) -> list[float]:
    """Min-max normalise to 0..1 so the two channels are actually comparable."""
    if not values:
        return []
    lo, hi = min(values), max(values)
    if hi - lo < 1e-9:
        return [1.0 if v > 0 else 0.0 for v in values]
    return [(v - lo) / (hi - lo) for v in values]


def _matrix_cosines(query_vec: list[float], matrix: np.ndarray) -> np.ndarray:
    """Cosine similarity of one query vector against a (N, d) matrix in a single BLAS call."""
    q = np.asarray(query_vec, dtype=np.float32)
    qn = float(np.linalg.norm(q))
    if qn <= 1e-9:
        return np.zeros(matrix.shape[0], dtype=np.float32)
    norms = np.linalg.norm(matrix, axis=1)
    denom = np.maximum(norms * qn, 1e-9)
    sims = (matrix @ q) / denom
    return np.clip(np.nan_to_num(sims, nan=0.0), 0.0, 1.0)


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
    fallback_embed_provider: str | None = None,
) -> KnowledgeDocument:
    kb = db.scalar(select(KnowledgeBase).where(KnowledgeBase.id == kb_id, KnowledgeBase.tenant_id == tenant_id))
    if kb is None:
        raise ValueError("KnowledgeBase not found in tenant")

    raw_text, file_type = extract_text_from_bytes(file_bytes, filename)
    cleaned = clean_text(raw_text)
    if not cleaned:
        raise ValueError("Uploaded document contains no extractable text")

    content_hash = hashlib.sha256(cleaned.encode("utf-8")).hexdigest()
    # Breadcrumb = document title, so an isolated chunk stays retrievable on its own.
    chunks = chunk_text(cleaned, breadcrumb=title)

    # Never degrade silently. If the real embedding provider fails and a fallback is
    # allowed, the document is stored as `degraded_embedding` with the reason recorded, so
    # the UI and retrieval_meta can point the operator at "rebuild index" instead of
    # serving low-quality vectors that look healthy.
    degraded_reason: str | None = None
    try:
        vectors, model_used = await llm_gateway.embed_texts(
            tenant_id=tenant_id,
            texts=chunks,
            override_provider=override_embed_provider,
            db=db,
        )
    except Exception as exc:  # noqa: BLE001 - recorded, optionally downgraded
        if not fallback_embed_provider:
            raise
        degraded_reason = f"{type(exc).__name__}: {exc}"[:500]
        vectors, model_used = await llm_gateway.embed_texts(
            tenant_id=tenant_id,
            texts=chunks,
            override_provider=fallback_embed_provider,
            db=db,
        )

    doc_status = "degraded_embedding" if degraded_reason else "indexed"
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
        status=doc_status,
        data_origin=data_origin,
        metadata_json={
            "embedding_model": model_used,
            **({"degraded_reason": degraded_reason} if degraded_reason else {}),
        },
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
    with_meta: bool = False,
    vector_weight: float | None = None,
    rerank: bool = False,
) -> list[dict[str, Any]] | tuple[list[dict[str, Any]], dict[str, Any]]:
    """Strict tenant-isolated hybrid retrieval: dense cosine + BM25, min-max fused.

    Differences from the previous implementation (all measured by scripts/rag_eval.py):
    - the lexical channel is real BM25 (IDF + length normalisation) instead of query-term
      coverage, so rare but decisive terms like "refund" outrank filler words;
    - dense and lexical scores are each min-max normalised before fusion, instead of the
      old hard switch `if vec_sim > 0`;
    - cosine similarity is computed in one BLAS matrix call rather than a Python loop;
    - embedding failures and vector-dimension mismatches are reported in `retrieval_meta`
      instead of silently collapsing to lexical-only search behind the caller's back.
    """
    stmt = (
        select(KnowledgeChunk, KnowledgeDocument)
        .join(KnowledgeDocument, KnowledgeChunk.document_id == KnowledgeDocument.id)
        .where(KnowledgeChunk.tenant_id == tenant_id, KnowledgeDocument.tenant_id == tenant_id)
    )
    if shop_id:
        stmt = stmt.where(
            (KnowledgeChunk.shop_id == shop_id) | KnowledgeChunk.shop_id.is_(None),
            (KnowledgeDocument.shop_id == shop_id) | KnowledgeDocument.shop_id.is_(None),
        )
    if kb_id:
        stmt = stmt.where(KnowledgeChunk.kb_id == kb_id, KnowledgeDocument.kb_id == kb_id)
    if doc_category:
        stmt = stmt.where(KnowledgeDocument.doc_category == doc_category)

    rows = db.execute(stmt).all()

    # 0.55 sits inside the measured plateau (alpha 0.3-0.6 all score R@1 95.45% on the
    # 22-case benchmark, while 0.65+ starts losing exact-identifier queries), biased toward
    # the dense channel because cross-lingual support (e.g. a Chinese query against English
    # policy documents) is the dominant traffic.
    alpha = 0.55 if vector_weight is None else max(0.0, min(1.0, vector_weight))
    meta: dict[str, Any] = {
        "retrieval_mode": "hybrid_vector",
        "embedding_model": "",
        "vector_dim": 0,
        "degraded": False,
        "degraded_reason": None,
        "vector_weight": round(alpha, 2),
        "bm25_weight": round(1.0 - alpha, 2),
        "candidate_chunks": len(rows),
        "dim_mismatch_chunks": 0,
    }
    if rerank:
        meta.update({"reranker": "phrase_identifier", "rerank_candidate_count": min(len(rows), max(top_k, RERANK_CANDIDATE_K))})
    if not rows:
        return ([], meta) if with_meta else []

    query_tokens = list(_tokenize_counts(query).keys())

    query_vec: list[float] = []
    embed_model = ""
    try:
        query_vecs, embed_model = await llm_gateway.embed_texts(
            tenant_id=tenant_id,
            texts=[query],
            override_provider=override_embed_provider,
            db=db,
        )
        query_vec = query_vecs[0] if query_vecs else []
    except Exception as exc:  # noqa: BLE001 - surfaced through retrieval_meta
        meta["degraded"] = True
        meta["retrieval_mode"] = "lexical_only"
        meta["degraded_reason"] = f"嵌入服务不可用，已退回 BM25 词法检索：{exc}"
    meta["embedding_model"] = embed_model

    # ---- dense channel (dimension-checked, mismatch counted instead of dropped silently) ----
    dim = len(query_vec)
    meta["vector_dim"] = dim
    vec_sims = [0.0] * len(rows)
    if dim:
        eligible_idx: list[int] = []
        eligible_vecs: list[list[float]] = []
        mismatch = 0
        for i, (chunk, _doc) in enumerate(rows):
            emb = chunk.embedding
            if not emb or len(emb) != dim:
                mismatch += 1
                continue
            eligible_idx.append(i)
            eligible_vecs.append(emb)
        meta["dim_mismatch_chunks"] = mismatch
        if eligible_vecs:
            sims = _matrix_cosines(query_vec, np.asarray(eligible_vecs, dtype=np.float32))
            for i, sim in zip(eligible_idx, sims):
                vec_sims[i] = float(sim)
        elif mismatch:
            meta["degraded"] = True
            meta["retrieval_mode"] = "lexical_only"
            meta["degraded_reason"] = (
                f"向量维度不匹配：库内 {mismatch}/{len(rows)} 个 chunk 的向量维度与查询向量（{dim} 维）不一致，"
                "该文档需要重建索引（POST /knowledge/documents/{id}/reindex）"
            )

    # ---- lexical channel: real BM25 ----
    docs_counts = [_tokenize_counts(chunk.content + " " + doc.title) for chunk, doc in rows]
    bm25 = _bm25_scores(query_tokens, docs_counts)

    use_vector = dim > 0 and any(v > 0 for v in vec_sims)
    if use_vector:
        v_norm = _minmax(vec_sims)
        l_norm = _minmax(bm25)
        fused = [alpha * v + (1.0 - alpha) * lex for v, lex in zip(v_norm, l_norm)]
    else:
        if not meta["degraded"]:
            meta["degraded"] = True
            meta["degraded_reason"] = "没有可用的语义向量，已退回 BM25 词法检索"
        meta["retrieval_mode"] = "lexical_only"
        fused = _minmax(bm25)

    scored: list[dict[str, Any]] = []
    for i, (chunk, doc) in enumerate(rows):
        scored.append(
            {
                "chunk_id": chunk.id,
                "document_id": doc.id,
                "doc_title": doc.title,
                "doc_category": doc.doc_category,
                "file_name": doc.file_name,
                "chunk_index": chunk.chunk_index,
                "citation_tag": f"[source:{doc.title}#chunk-{chunk.chunk_index}]",
                "score": round(float(fused[i]), 4),
                "vector_score": round(float(vec_sims[i]), 4),
                "lexical_score": round(float(bm25[i]), 4),
                "embedding_model": embed_model or "lexical_only",
                "content": chunk.content,
            }
        )

    scored.sort(key=lambda x: x["score"], reverse=True)
    if rerank:
        scored = rerank_retrieved_candidates(query, scored[:max(top_k, RERANK_CANDIDATE_K)])
    top = scored[:top_k]
    if with_meta:
        return top, meta
    return top


async def reindex_document(
    db: Session,
    *,
    tenant_id: str,
    document_id: str,
    override_embed_provider: str | None = None,
) -> dict[str, Any]:
    """Recompute embeddings for an existing document's chunks.

    Needed because a document indexed while the embedding provider was down keeps its
    degraded vectors forever, and a dimension upgrade (256-dim n-gram -> 1024-dim bge-m3)
    makes those chunks unretrievable. Re-chunking is not attempted: the original text is
    not persisted, so only the vectors are refreshed. New uploads get better chunking.
    """
    doc = db.scalar(
        select(KnowledgeDocument).where(
            KnowledgeDocument.id == document_id, KnowledgeDocument.tenant_id == tenant_id
        )
    )
    if doc is None:
        raise ValueError("Document not found in tenant")

    chunks = db.scalars(
        select(KnowledgeChunk)
        .where(KnowledgeChunk.document_id == doc.id, KnowledgeChunk.tenant_id == tenant_id)
        .order_by(KnowledgeChunk.chunk_index.asc())
    ).all()
    if not chunks:
        raise ValueError("Document has no chunks to reindex")

    texts = [c.content for c in chunks]
    before_dim = len(chunks[0].embedding) if chunks[0].embedding else 0
    vectors, model_used = await llm_gateway.embed_texts(
        tenant_id=tenant_id,
        texts=texts,
        override_provider=override_embed_provider,
        db=db,
    )
    for chunk, vec in zip(chunks, vectors):
        chunk.embedding = vec
        chunk.embedding_model = model_used

    doc.metadata_json = {
        **(doc.metadata_json or {}),
        "embedding_model": model_used,
        "reindexed_at": datetime.now(UTC).isoformat(),
    }
    db.commit()
    return {
        "document_id": doc.id,
        "doc_title": doc.title,
        "chunks_reindexed": len(chunks),
        "embedding_model": model_used,
        "vector_dim": len(vectors[0]) if vectors else 0,
        "previous_dim": before_dim,
    }
