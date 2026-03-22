from datetime import datetime

from sqlalchemy import case, func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from .models import Document, Page, Section


class DocumentStore:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ── Document CRUD ────────────────────────────────────────────

    async def upsert_document(
        self,
        doc_id: str,
        title: str,
        summary: str,
        *,
        doc_type: str | None = None,
        tags: list[str] | None = None,
        correspondent: str | None = None,
        page_count: int | None = None,
        is_scanned: bool | None = None,
        paperless_updated_at: datetime | None = None,
    ) -> None:
        stmt = pg_insert(Document.__table__).values(
            doc_id=doc_id,
            title=title,
            summary=summary,
            doc_type=doc_type,
            tags=tags,
            correspondent=correspondent,
            page_count=page_count,
            is_scanned=is_scanned,
            paperless_updated_at=paperless_updated_at,
            indexed_at=datetime.utcnow(),
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=["doc_id"],
            set_={
                "title": stmt.excluded.title,
                "summary": stmt.excluded.summary,
                "doc_type": stmt.excluded.doc_type,
                "tags": stmt.excluded.tags,
                "correspondent": stmt.excluded.correspondent,
                "page_count": stmt.excluded.page_count,
                "is_scanned": stmt.excluded.is_scanned,
                "paperless_updated_at": stmt.excluded.paperless_updated_at,
                "indexed_at": datetime.utcnow(),
            },
        )
        await self.session.execute(stmt)
        await self.session.commit()

    async def get_document(self, doc_id: str) -> Document | None:
        result = await self.session.execute(select(Document).where(Document.doc_id == doc_id))
        return result.scalar_one_or_none()

    async def get_all_documents(self) -> list[Document]:
        result = await self.session.execute(select(Document))
        return list(result.scalars().all())

    async def search_documents(self, keywords: list[str], limit: int = 10) -> list[tuple[Document, int]]:
        """Search documents by keywords using SQL ILIKE on title and summary.

        Returns list of (Document, score) tuples sorted by relevance score descending.
        Title matches are weighted 3x. Requires at least one title match.
        """
        if not keywords:
            return []

        # Build scoring expression: 3 points per title keyword, 1 per summary keyword
        title_scores = []
        summary_scores = []
        title_match_count = []
        for kw in keywords:
            pattern = f"%{kw}%"
            title_scores.append(case((Document.title.ilike(pattern), 3), else_=0))
            summary_scores.append(case((Document.summary.ilike(pattern), 1), else_=0))
            title_match_count.append(case((Document.title.ilike(pattern), 1), else_=0))

        total_score = sum(title_scores) + sum(summary_scores)
        title_hits = sum(title_match_count)

        stmt = (
            select(Document, total_score.label("score"))
            .where(title_hits >= 1)
            .where(total_score >= 2)
            .order_by(total_score.desc())
            .limit(limit)
        )

        result = await self.session.execute(stmt)
        return [(row[0], row[1]) for row in result.all()]

    async def document_exists(self, doc_id: str) -> bool:
        result = await self.session.execute(
            select(func.count()).select_from(Document).where(Document.doc_id == doc_id)
        )
        return result.scalar() > 0

    # ── Section CRUD ─────────────────────────────────────────────

    async def upsert_sections(self, doc_id: str, sections: list[dict]) -> list[Section]:
        """Insert or replace all sections for a document."""
        # Delete existing sections via raw SQL to avoid ORM cascade issues
        await self.session.execute(
            text("DELETE FROM sections WHERE doc_id = :doc_id"),
            {"doc_id": doc_id},
        )
        await self.session.flush()

        result = []
        for s in sections:
            section = Section(
                doc_id=doc_id,
                label=s["label"],
                page_start=s["page_start"],
                page_end=s["page_end"],
                summary=s["summary"],
                summary_embedding=s.get("summary_embedding"),
            )
            self.session.add(section)
            result.append(section)

        await self.session.commit()
        return result

    async def get_sections_for_doc(self, doc_id: str) -> list[Section]:
        result = await self.session.execute(
            select(Section).where(Section.doc_id == doc_id).order_by(Section.page_start)
        )
        return list(result.scalars().all())

    # ── Page CRUD ────────────────────────────────────────────────

    async def upsert_page(
        self,
        doc_id: str,
        page_num: int,
        *,
        section_id: str | None = None,
        text_content: str | None = None,
        image_descriptions: list[str] | None = None,
        source: str | None = None,
        content_embedding: list[float] | None = None,
        commit: bool = True,
    ) -> None:
        stmt = pg_insert(Page.__table__).values(
            doc_id=doc_id,
            page_num=page_num,
            section_id=section_id,
            text_content=text_content,
            image_descriptions=image_descriptions,
            source=source,
            content_embedding=content_embedding,
        )
        stmt = stmt.on_conflict_do_update(
            constraint="pages_doc_id_page_num_key",
            set_={
                "section_id": stmt.excluded.section_id,
                "text_content": stmt.excluded.text_content,
                "image_descriptions": stmt.excluded.image_descriptions,
                "source": stmt.excluded.source,
                "content_embedding": stmt.excluded.content_embedding,
            },
        )
        await self.session.execute(stmt)
        if commit:
            await self.session.commit()

    async def get_page(self, doc_id: str, page_num: int) -> Page | None:
        result = await self.session.execute(
            select(Page).where(Page.doc_id == doc_id, Page.page_num == page_num)
        )
        return result.scalar_one_or_none()

    async def get_pages_for_section(self, section_id: str) -> list[Page]:
        result = await self.session.execute(
            select(Page).where(Page.section_id == section_id).order_by(Page.page_num)
        )
        return list(result.scalars().all())

    async def get_pages_for_doc(self, doc_id: str) -> list[Page]:
        result = await self.session.execute(
            select(Page).where(Page.doc_id == doc_id).order_by(Page.page_num)
        )
        return list(result.scalars().all())
