"""Detection strategy: classify a PDF as DIGITAL, SCANNED, or MIXED.

Uses image-coverage analysis (adapted from LocalRAG PDFUtilities) for
more robust classification than simple character counting.
"""

import logging
import os
from enum import Enum

import fitz  # PyMuPDF

logger = logging.getLogger(__name__)

MIN_CHARS_PER_PAGE = int(os.getenv("MIN_CHARS_PER_PAGE", "200"))
SCANNED_THRESHOLD = float(os.getenv("SCANNED_THRESHOLD", "0.6"))
IMAGE_COVERAGE_THRESHOLD = 0.85


class DocType(str, Enum):
    DIGITAL = "digital"
    SCANNED = "scanned"
    MIXED = "mixed"
    PAPERLESS_CACHE = "paperless_cache"


def classify_from_paperless_content(content: str, page_count: int | None) -> DocType | None:
    """Fast path: if paperless already has good OCR content, skip re-extraction.

    Large documents (>5 pages) always need real PDF extraction for accurate
    page boundaries, images, and diagrams.
    """
    if not content or not page_count or page_count == 0:
        return None
    if page_count > 5:
        return None
    avg_chars = len(content) / page_count
    if avg_chars > MIN_CHARS_PER_PAGE:
        return DocType.PAPERLESS_CACHE
    return None


def classify_page(page: fitz.Page) -> DocType:
    """Classify a single page using image coverage analysis.

    - >85% image coverage → SCANNED
    - Has extractable text → DIGITAL
    - Has images but no text → SCANNED
    - No images and no text → DIGITAL (blank page)
    """
    text = page.get_text().strip()
    images_info = page.get_image_info(xrefs=True)

    page_area = page.rect.get_area()
    total_image_area = 0.0
    for img in images_info:
        bbox = fitz.Rect(img["bbox"])
        total_image_area += bbox.get_area()

    image_coverage = total_image_area / page_area if page_area > 0 else 0

    if image_coverage > IMAGE_COVERAGE_THRESHOLD:
        return DocType.SCANNED
    elif text:
        return DocType.DIGITAL
    elif len(images_info) > 0:
        return DocType.SCANNED
    else:
        return DocType.DIGITAL


def classify_pdf(pdf_bytes: bytes) -> tuple[DocType, dict[int, DocType]]:
    """Classify a PDF and each of its pages.

    Returns:
        (overall_type, page_types) where page_types maps page_num → DocType
    """
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    total_pages = len(doc)
    if total_pages == 0:
        doc.close()
        return DocType.SCANNED, {}

    page_types: dict[int, DocType] = {}
    for page in doc:
        page_types[page.number] = classify_page(page)

    doc.close()

    scanned_count = sum(1 for t in page_types.values() if t == DocType.SCANNED)
    scanned_ratio = scanned_count / total_pages

    if scanned_ratio > SCANNED_THRESHOLD:
        overall = DocType.SCANNED
    elif scanned_ratio < (1 - SCANNED_THRESHOLD):
        overall = DocType.DIGITAL
    else:
        overall = DocType.MIXED

    return overall, page_types
