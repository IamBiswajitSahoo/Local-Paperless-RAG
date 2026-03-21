"""Check what's in the database tables.

Usage: uv run python scripts/check_db.py
"""

import asyncio
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipelines"))

from store.db import async_session
from store.document_store import DocumentStore


async def main() -> None:
    async with async_session() as session:
        store = DocumentStore(session)

        docs = await store.get_all_documents()
        print(f"Documents: {len(docs)}")
        for d in docs:
            print(f"  {d.doc_id}: {d.title} ({d.page_count} pages)")

        from sqlalchemy import text
        result = await session.execute(text("SELECT COUNT(*) FROM sections"))
        sec_count = result.scalar()
        print(f"\nSections: {sec_count}")

        result = await session.execute(text("SELECT DISTINCT doc_id FROM sections"))
        sec_docs = [r[0] for r in result.fetchall()]
        print(f"  doc_ids in sections: {sec_docs}")

        result = await session.execute(text("SELECT COUNT(*) FROM pages"))
        page_count = result.scalar()
        print(f"\nPages: {page_count}")

        result = await session.execute(text("SELECT DISTINCT doc_id FROM pages"))
        page_docs = [r[0] for r in result.fetchall()]
        print(f"  doc_ids in pages: {page_docs}")


if __name__ == "__main__":
    asyncio.run(main())
