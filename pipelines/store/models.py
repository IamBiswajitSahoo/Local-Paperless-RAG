from datetime import datetime
from uuid import uuid4

from pgvector.sqlalchemy import Vector
from sqlalchemy import ARRAY, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Document(Base):
    __tablename__ = "documents"

    doc_id: Mapped[str] = mapped_column(String, primary_key=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    doc_type: Mapped[str | None] = mapped_column(Text)
    tags: Mapped[list[str] | None] = mapped_column(ARRAY(Text))
    correspondent: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    page_count: Mapped[int | None] = mapped_column(Integer)
    is_scanned: Mapped[bool | None] = mapped_column(Boolean)
    paperless_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    indexed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)

    sections: Mapped[list["Section"]] = relationship(back_populates="document", cascade="all, delete-orphan")
    pages: Mapped[list["Page"]] = relationship(back_populates="document", cascade="all, delete-orphan")


class Section(Base):
    __tablename__ = "sections"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=lambda: str(uuid4()))
    doc_id: Mapped[str] = mapped_column(String, ForeignKey("documents.doc_id", ondelete="CASCADE"))
    label: Mapped[str] = mapped_column(Text, nullable=False)
    page_start: Mapped[int] = mapped_column(Integer, nullable=False)
    page_end: Mapped[int] = mapped_column(Integer, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    summary_embedding = mapped_column(Vector(768), nullable=True)

    document: Mapped["Document"] = relationship(back_populates="sections")
    pages: Mapped[list["Page"]] = relationship(back_populates="section", cascade="all, delete-orphan")


class Page(Base):
    __tablename__ = "pages"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=lambda: str(uuid4()))
    doc_id: Mapped[str] = mapped_column(String, ForeignKey("documents.doc_id", ondelete="CASCADE"))
    section_id: Mapped[str | None] = mapped_column(UUID(as_uuid=False), ForeignKey("sections.id", ondelete="CASCADE"))
    page_num: Mapped[int] = mapped_column(Integer, nullable=False)
    text_content: Mapped[str | None] = mapped_column(Text)
    image_descriptions: Mapped[list[str] | None] = mapped_column(ARRAY(Text))
    source: Mapped[str | None] = mapped_column(Text)
    content_embedding = mapped_column(Vector(768), nullable=True)

    document: Mapped["Document"] = relationship(back_populates="pages")
    section: Mapped["Section | None"] = relationship(back_populates="pages")

    __table_args__ = (UniqueConstraint("doc_id", "page_num"),)
