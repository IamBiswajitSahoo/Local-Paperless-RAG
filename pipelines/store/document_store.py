from datetime import UTC, datetime

from sqlalchemy import case, cast, delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.types import Text as TextType

from .models import WikiIndex


class DocumentStore:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def upsert_index(
        self,
        paperless_id: int,
        slug: str,
        title: str,
        raw_path: str,
        *,
        doc_type: str | None = None,
        correspondent: str | None = None,
        tags: list[str] | None = None,
        entity: str | None = None,
        wiki_path: str | None = None,
        page_count: int | None = None,
        paperless_modified: datetime | None = None,
    ) -> str:
        """Insert or update a wiki_index row for an ingested document.

        Returns 'insert' if a new row was created, 'update' if an existing
        row was updated.
        """
        existing = await self.get_by_paperless_id(paperless_id)
        action = "update" if existing else "insert"

        stmt = pg_insert(WikiIndex.__table__).values(
            paperless_id=paperless_id,
            slug=slug,
            title=title,
            raw_path=raw_path,
            doc_type=doc_type,
            correspondent=correspondent,
            tags=tags,
            entity=entity,
            wiki_path=wiki_path,
            page_count=page_count,
            paperless_modified=paperless_modified,
            indexed_at=datetime.now(UTC),
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=["paperless_id"],
            set_={
                "slug": stmt.excluded.slug,
                "title": stmt.excluded.title,
                "raw_path": stmt.excluded.raw_path,
                "doc_type": stmt.excluded.doc_type,
                "correspondent": stmt.excluded.correspondent,
                "tags": stmt.excluded.tags,
                "entity": stmt.excluded.entity,
                "wiki_path": stmt.excluded.wiki_path,
                "page_count": stmt.excluded.page_count,
                "paperless_modified": stmt.excluded.paperless_modified,
                "indexed_at": datetime.now(UTC),
            },
        )
        await self.session.execute(stmt)
        await self.session.commit()
        return action

    async def search_index(
        self, keywords: list[str], limit: int = 10
    ) -> list[tuple[WikiIndex, int]]:
        """Search wiki_index by keywords using ILIKE on title, correspondent, and tags.

        Returns list of (WikiIndex, score) tuples sorted by relevance.
        Title matches weighted 3x, correspondent 2x, tags 1x.
        """
        if not keywords:
            return []

        tags_text = func.coalesce(
            func.array_to_string(WikiIndex.tags, " "), cast("", TextType),
        )

        title_scores = []
        other_scores = []
        for kw in keywords:
            pattern = f"%{kw}%"
            title_scores.append(case((WikiIndex.title.ilike(pattern), 3), else_=0))
            other_scores.append(
                case((WikiIndex.correspondent.ilike(pattern), 2), else_=0),
            )
            other_scores.append(
                case((tags_text.ilike(pattern), 1), else_=0),
            )

        total_score = sum(title_scores) + sum(other_scores)

        stmt = (
            select(WikiIndex, total_score.label("score"))
            .where(total_score >= 2)
            .order_by(total_score.desc())
            .limit(limit)
        )

        result = await self.session.execute(stmt)
        return [(row[0], row[1]) for row in result.all()]

    async def get_by_paperless_id(self, paperless_id: int) -> WikiIndex | None:
        """Look up a single document by its paperless-ngx ID. Returns None if not ingested."""
        result = await self.session.execute(
            select(WikiIndex).where(WikiIndex.paperless_id == paperless_id)
        )
        return result.scalar_one_or_none()

    async def delete_by_paperless_id(self, paperless_id: int) -> bool:
        """Delete a wiki_index row by paperless_id.

        Returns True if a row was deleted, False if no matching row existed.
        """
        result = await self.session.execute(
            delete(WikiIndex).where(WikiIndex.paperless_id == paperless_id)
        )
        await self.session.commit()
        return result.rowcount > 0
