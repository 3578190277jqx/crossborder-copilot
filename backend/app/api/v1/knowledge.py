"""Enterprise Knowledge Base (RAG) upload, chunk inspection, search testing, and management."""

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user, require_roles
from app.models.knowledge import KnowledgeBase, KnowledgeChunk, KnowledgeDocument
from app.services.rag_service import ingest_document, reindex_document, retrieve_knowledge

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


class CreateKBRequest(BaseModel):
    name: str
    category: str = "general"
    description: str = ""
    shop_id: str | None = None


class SearchKBRequest(BaseModel):
    query: str
    kb_id: str | None = None
    doc_category: str | None = None
    top_k: int = 5
    rerank: bool = False


@router.get("/bases")
def list_knowledge_bases(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(KnowledgeBase).where(KnowledgeBase.tenant_id == user.tenant_id).order_by(KnowledgeBase.created_at.desc())
    ).all()
    return [
        {
            "id": kb.id,
            "name": kb.name,
            "category": kb.category,
            "description": kb.description,
            "embedding_model": kb.embedding_model,
            "shop_id": kb.shop_id,
        }
        for kb in rows
    ]


@router.post("/bases")
def create_knowledge_base(
    body: CreateKBRequest,
    user: CurrentUser = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
):
    kb = KnowledgeBase(
        tenant_id=user.tenant_id,
        shop_id=body.shop_id,
        name=body.name,
        category=body.category,
        description=body.description,
        embedding_model=get_settings().default_embedding_model,
    )
    db.add(kb)
    db.commit()
    db.refresh(kb)
    return {"id": kb.id, "name": kb.name}


@router.get("/documents")
def list_documents(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(KnowledgeDocument)
        .where(KnowledgeDocument.tenant_id == user.tenant_id)
        .order_by(KnowledgeDocument.created_at.desc())
    ).all()
    return [
        {
            "id": d.id,
            "kb_id": d.kb_id,
            "title": d.title,
            "file_name": d.file_name,
            "file_type": d.file_type,
            "doc_category": d.doc_category,
            "language": d.language,
            "chunk_count": d.chunk_count,
            "status": d.status,
            "data_origin": d.data_origin,
            "embedding_model": d.metadata_json.get("embedding_model", ""),
            "created_at": d.created_at.isoformat(),
        }
        for d in rows
    ]


@router.get("/documents/{doc_id}/chunks")
def list_document_chunks(doc_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(KnowledgeChunk)
        .where(KnowledgeChunk.document_id == doc_id, KnowledgeChunk.tenant_id == user.tenant_id)
        .order_by(KnowledgeChunk.chunk_index.asc())
    ).all()
    return [
        {
            "id": c.id,
            "chunk_index": c.chunk_index,
            "content": c.content,
            "embedding_model": c.embedding_model,
            "vector_dim": len(c.embedding) if c.embedding else 0,
        }
        for c in rows
    ]


@router.post("/documents/upload")
async def upload_document(
    file: UploadFile = File(...),
    kb_id: str = Form(""),
    title: str = Form(""),
    doc_category: str = Form("faq"),
    language: str = Form("multi"),
    user: CurrentUser = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
):
    resolved_kb = kb_id
    if not resolved_kb:
        kb = db.scalar(select(KnowledgeBase).where(KnowledgeBase.tenant_id == user.tenant_id))
        if kb is None:
            raise HTTPException(status_code=400, detail="No KnowledgeBase available")
        resolved_kb = kb.id
    raw_bytes = await file.read()
    try:
        doc = await ingest_document(
            db,
            tenant_id=user.tenant_id,
            kb_id=resolved_kb,
            title=title or (file.filename or "Uploaded Document"),
            filename=file.filename or "document.txt",
            file_bytes=raw_bytes,
            doc_category=doc_category,
            language=language,
            data_origin="enterprise_upload",
        )
        return {
            "id": doc.id,
            "title": doc.title,
            "chunk_count": doc.chunk_count,
            "status": doc.status,
            "embedding_model": doc.metadata_json.get("embedding_model", ""),
        }
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/search")
async def search_knowledge(
    body: SearchKBRequest,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    hits, meta = await retrieve_knowledge(
        db,
        tenant_id=user.tenant_id,
        query=body.query,
        kb_id=body.kb_id,
        doc_category=body.doc_category,
        top_k=body.top_k,
        with_meta=True,
        rerank=body.rerank,
    )
    # retrieval_meta exposes whether dense retrieval actually ran. Without it, a silent
    # fallback to lexical-only search looks identical to a healthy semantic search.
    return {"query": body.query, "hit_count": len(hits), "hits": hits, "retrieval_meta": meta}


@router.post("/documents/{doc_id}/reindex")
async def reindex_document_chunks(
    doc_id: str,
    user: CurrentUser = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
):
    """Recompute chunk embeddings (e.g. after the embedding provider recovered)."""
    try:
        result = await reindex_document(db, tenant_id=user.tenant_id, document_id=doc_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - provider failure must surface verbatim
        raise HTTPException(status_code=502, detail=f"重索引失败（嵌入服务异常）：{exc}") from exc
    return result


@router.delete("/documents/{doc_id}")
def delete_document(
    doc_id: str,
    user: CurrentUser = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
):
    doc = db.scalar(
        select(KnowledgeDocument).where(KnowledgeDocument.id == doc_id, KnowledgeDocument.tenant_id == user.tenant_id)
    )
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    db.delete(doc)
    db.commit()
    return {"deleted": True, "id": doc_id}
