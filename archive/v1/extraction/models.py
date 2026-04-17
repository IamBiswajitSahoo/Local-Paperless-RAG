"""Shared data models for the extraction pipeline."""

from pydantic import BaseModel, Field


class ExtractedPage(BaseModel):
    """Extracted content from a single PDF page (digital or scanned)."""

    page_num: int
    text: str = ""
    images: list[bytes] = Field(default_factory=list)
    is_diagram: bool = False
    source: str = "digital"  # "digital", "ocr", "paperless_cache"

    model_config = {"arbitrary_types_allowed": True}


class SectionInfo(BaseModel):
    """A logical section of a document."""

    label: str
    page_start: int
    page_end: int
    summary: str = ""
