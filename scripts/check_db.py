"""Check what's in the wiki_index table.

Usage: uv run python scripts/check_db.py
"""

import asyncio
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipelines"))

from sqlalchemy import func, select
from store.db import async_session
from store.models import WikiIndex


async def main() -> None:
    async with async_session() as session:
        count = await session.scalar(select(func.count()).select_from(WikiIndex))
        print(f"wiki_index: {count} rows\n")

        if count == 0:
            print("(empty — no documents ingested yet)")
            return

        rows = (await session.execute(
            select(WikiIndex).order_by(WikiIndex.indexed_at.desc())
        )).scalars().all()

        for row in rows:
            tags = ", ".join(row.tags) if row.tags else ""
            print(f"  [{row.paperless_id}] {row.title}")
            print(f"         type={row.doc_type}  correspondent={row.correspondent}")
            print(f"         tags=[{tags}]")
            print(f"         wiki={row.wiki_path}  pages={row.page_count}")
            print()


if __name__ == "__main__":
    asyncio.run(main())
