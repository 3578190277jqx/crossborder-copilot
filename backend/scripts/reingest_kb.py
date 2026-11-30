"""Re-ingest the seeded knowledge documents with the improved chunker.

Why: documents ingested before the chunker fix start some chunks mid-word
(e.g. "-cleared for orders under EUR 150).") because the old code overlapped by raw
characters. `KnowledgeDocument` does not persist the original text, so re-chunking can
only be done from the seed source itself.

Usage:
    ./.venv/Scripts/python.exe scripts/reingest_kb.py
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, delete, func, select  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.models.knowledge import KnowledgeBase, KnowledgeChunk, KnowledgeDocument  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from app.seed.bootstrap import KB_DOCS  # noqa: E402
from app.services.rag_service import ingest_document  # noqa: E402


async def main() -> None:
    settings = get_settings()
    engine = create_engine(settings.database_url)
    Session = sessionmaker(bind=engine)

    with Session() as db:
        tenant = db.scalar(select(Tenant))
        kb = db.scalar(select(KnowledgeBase).where(KnowledgeBase.tenant_id == tenant.id))
        if kb is None:
            raise SystemExit("no knowledge base for tenant; run the seed first")

        old_chunks = db.scalar(
            select(func.count()).select_from(KnowledgeChunk).where(KnowledgeChunk.tenant_id == tenant.id)
        )
        old_docs = db.scalar(
            select(func.count()).select_from(KnowledgeDocument).where(KnowledgeDocument.tenant_id == tenant.id)
        )
        print(f"before: documents={old_docs} chunks={old_chunks}")

        db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.tenant_id == tenant.id))
        db.execute(delete(KnowledgeDocument).where(KnowledgeDocument.tenant_id == tenant.id))
        db.commit()

        for spec in KB_DOCS:
            doc = await ingest_document(
                db,
                tenant_id=tenant.id,
                kb_id=kb.id,
                title=spec["title"],
                filename=spec["file_name"],
                file_bytes=spec["content"].encode("utf-8"),
                doc_category=spec["category"],
                language=spec["language"],
                data_origin="simulated",
            )
            print(
                f"  OK {doc.title[:46]:46} chunks={doc.chunk_count} "
                f"status={doc.status} model={doc.metadata_json.get('embedding_model')}"
            )

        new_chunks = db.scalar(
            select(func.count()).select_from(KnowledgeChunk).where(KnowledgeChunk.tenant_id == tenant.id)
        )
        print(f"after: documents={len(KB_DOCS)} chunks={new_chunks}")


if __name__ == "__main__":
    asyncio.run(main())
