"""Tests for the RAG retrieval rework (chunking, BM25, fusion, degradation reporting).

Each test corresponds to a defect found in the Phase-1 audit:
- character-level overlap produced chunks starting with broken words;
- the "lexical" channel was query-term coverage, not BM25 (no IDF, no length norm);
- embedding failures and vector-dimension mismatches silently fell back to lexical-only.
"""

import asyncio

import pytest
from sqlalchemy import select

from app.models.knowledge import KnowledgeBase, KnowledgeChunk, KnowledgeDocument
from app.models.tenant import Tenant
from app.services import rag_service as rs


# ---------------------------------------------------------------- chunking


def test_chunk_text_hard_slice_marks_continuation():
    """A paragraph with no sentence breaks must not produce a silent mid-word chunk."""
    long_no_punct = "x" * 700
    chunks = rs.chunk_text(long_no_punct, chunk_size=200, overlap=0)
    assert len(chunks) >= 3
    assert chunks[0] == "x" * 200
    # Continuation chunks are explicitly marked so a reader/searcher can tell they were cut.
    assert all(c.startswith("…") for c in chunks[1:])


def test_chunk_text_injects_breadcrumb():
    chunks = rs.chunk_text("hello world\n\nsecond paragraph", breadcrumb="Doc Title")
    assert chunks, "expected at least one chunk"
    assert all(c.startswith("[Doc Title]\n") for c in chunks)


def test_chunk_text_respects_budget():
    text = "\n\n".join(f"Paragraph number {i} talks about refunds and returns." for i in range(40))
    chunks = rs.chunk_text(text, chunk_size=300, overlap=60)
    for c in chunks:
        # Breadcrumb is not present here, so the raw budget applies.
        assert len(c) <= 300 + 2, f"chunk over budget: {len(c)}"


# ---------------------------------------------------------------- BM25


def test_bm25_idf_downweights_ubiquitous_terms():
    """"refund" appears once, "policy" appears in every doc: the rare term must score higher."""
    docs = [rs._tokenize_counts(t) for t in ["refund policy", "shipping policy", "return policy"]]
    rare = rs._bm25_scores(["refund"], docs)
    common = rs._bm25_scores(["policy"], docs)
    assert rare[0] > common[0]
    assert rare[0] > 0.0


def test_bm25_length_normalisation_penalises_padding():
    """Same term frequency, but the padded doc has a worse score."""
    docs = [
        rs._tokenize_counts("refund"),
        rs._tokenize_counts("refund " + " ".join(["padding"] * 50)),
    ]
    scores = rs._bm25_scores(["refund"], docs)
    assert scores[0] > scores[1]


def test_bm25_empty_query_is_zero():
    docs = [rs._tokenize_counts("anything here")]
    assert rs._bm25_scores([], docs) == [0.0]


# ---------------------------------------------------------------- fusion helpers


def test_minmax_normalises_to_unit_range():
    out = rs._minmax([1.0, 3.0, 5.0])
    assert out[0] == 0.0 and out[-1] == 1.0


def test_minmax_constant_input_is_not_a_division_by_zero():
    assert rs._minmax([2.0, 2.0]) == [1.0, 1.0]


# ---------------------------------------------------------------- degradation reporting


@pytest.fixture()
def kb_with_dim_mismatch(db_session):
    """A tenant KB whose chunk vectors do not match the query vector dimension."""
    from app.seed.bootstrap import ensure_seed_data

    asyncio.run(ensure_seed_data(db_session))
    tenant = db_session.scalar(select(Tenant))
    kb = db_session.scalar(select(KnowledgeBase).where(KnowledgeBase.tenant_id == tenant.id))

    doc = KnowledgeDocument(
        tenant_id=tenant.id,
        kb_id=kb.id,
        title="Mismatched Dim Doc",
        file_name="mismatch.md",
        file_type="md",
        doc_category="faq",
        language="en",
        content_hash="deadbeef" * 8,
        chunk_count=1,
        status="indexed",
        data_origin="simulated",
        metadata_json={"embedding_model": "legacy:4"},
    )
    db_session.add(doc)
    db_session.flush()
    db_session.add(
        KnowledgeChunk(
            tenant_id=tenant.id,
            kb_id=kb.id,
            document_id=doc.id,
            chunk_index=0,
            content="Mismatched Dim Doc refund policy for legacy vectors",
            embedding_model="legacy:4",
            embedding=[0.1, 0.2, 0.3, 0.4],
            metadata_json={},
        )
    )
    db_session.commit()
    return db_session, tenant.id, doc.id


def test_retrieval_meta_reports_dimension_mismatch(kb_with_dim_mismatch, monkeypatch):
    db, tenant_id, _doc_id = kb_with_dim_mismatch

    async def fake_embed_texts(*, tenant_id, texts, override_provider=None, db=None, **kwargs):
        return [[0.1] * 8 for _ in texts], "fake:8"

    monkeypatch.setattr(rs.llm_gateway, "embed_texts", fake_embed_texts)

    results, meta = asyncio.run(
        rs.retrieve_knowledge(db, tenant_id=tenant_id, query="refund policy", with_meta=True)
    )

    assert meta["degraded"] is True
    assert meta["retrieval_mode"] == "lexical_only"
    assert meta["dim_mismatch_chunks"] >= 1
    assert "维度" in (meta["degraded_reason"] or "")
    # Lexical retrieval still returns something instead of an empty list.
    assert results, "degraded retrieval must still return BM25 hits"


def test_retrieval_meta_marks_embedding_failure(db_session, monkeypatch):
    from app.seed.bootstrap import ensure_seed_data

    asyncio.run(ensure_seed_data(db_session))
    tenant = db_session.scalar(select(Tenant))

    async def boom(**kwargs):
        raise RuntimeError("ollama down")

    monkeypatch.setattr(rs.llm_gateway, "embed_texts", boom)

    results, meta = asyncio.run(
        rs.retrieve_knowledge(db_session, tenant_id=tenant.id, query="refund", with_meta=True)
    )

    assert meta["degraded"] is True
    assert "嵌入服务不可用" in (meta["degraded_reason"] or "")
    assert results, "an embedding outage must not zero out retrieval"
