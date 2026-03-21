"""Pydantic models for Paperless-ngx API responses."""

from pydantic import BaseModel, Field


class PaperlessDocument(BaseModel):
    """Represents a document from Paperless-ngx."""

    id: int
    title: str
    content: str | None = None
    created: str | None = None
    modified: str | None = None
    added: str | None = None
    correspondent: int | None = None
    document_type: int | None = None
    storage_path: int | None = None
    tags: list[int] = Field(default_factory=list)
    archive_serial_number: int | None = None
    original_file_name: str | None = None
    page_count: int | None = None


class PaginatedPaperlessDocuments(BaseModel):
    """Paginated list of documents from Paperless-ngx."""

    count: int
    next: str | None = None
    previous: str | None = None
    results: list[PaperlessDocument] = Field(default_factory=list)


class PaperlessTag(BaseModel):
    """Represents a tag from Paperless-ngx."""

    id: int
    name: str
    slug: str
    color: str | None = None
    text_color: str | None = None
    match: str | None = None
    matching_algorithm: int | None = None
    is_insensitive: bool = True
    document_count: int | None = None


class PaperlessCorrespondent(BaseModel):
    """Represents a correspondent from Paperless-ngx."""

    id: int
    name: str
    slug: str
    match: str | None = None
    matching_algorithm: int | None = None
    is_insensitive: bool = True
    document_count: int | None = None


class PaperlessDocumentType(BaseModel):
    """Represents a document type from Paperless-ngx."""

    id: int
    name: str
    slug: str
    match: str | None = None
    matching_algorithm: int | None = None
    is_insensitive: bool = True
    document_count: int | None = None
