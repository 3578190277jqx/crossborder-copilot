"""Recompute embeddings for every document in the tenant knowledge base.

Why this exists: documents indexed while the embedding provider was unavailable kept
their `local_ngram:256` fallback vectors forever, and those chunks silently became
unretrievable once queries moved to 1024-dim bge-m3.

Usage:
    ./.venv/Scripts/python.exe scripts/reindex_kb.py
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.models.knowledge import KnowledgeDocument  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from app.services.rag_service import reindex_document  # noqa: E402


async def main() -> None:
    settings = get_settings()
    engine = create_engine(settings.database_url)
    Session = sessionmaker(bind=engine)

    with Session() as db:
        tenant = db.scalar(select(Tenant))
        tenant_id = tenant.id
        docs = db.scalars(
            select(KnowledgeDocument).where(KnowledgeDocument.tenant_id == tenant_id)
        ).all()
        print(f"tenant={tenant_id}  documents={len(docs)}")
        for doc in docs:
            try:
                res = await reindex_document(db, tenant_id=tenant_id, document_id=doc.id)
                print(
                    f"  OK  {res['doc_title'][:48]:48} chunks={res['chunks_reindexed']} "
                    f"dim {res['previous_dim']} -> {res['vector_dim']} ({res['embedding_model']})"
                )
            except Exception as exc:  # noqa: BLE001
                print(f"  ERR {doc.title[:48]:48} {exc}")


if __name__ == "__main__":
    asyncio.run(main())
