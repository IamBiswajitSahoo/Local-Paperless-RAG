"""Detection strategy: classify a PDF as DIGITAL, SCANNED, or MIXED.

Uses image-coverage analysis (adapted from LocalRAG PDFUtilities) for
more robust classification than simple character counting.
"""

import logging
import os
from enum import Enum

import fitz  # PyMuPDF
import httpx

logger = logging.getLogger(__name__)

MIN_CHARS_PER_PAGE = int(os.getenv("MIN_CHARS_PER_PAGE", "200"))
SCANNED_THRESHOLD = float(os.getenv("SCANNED_THRESHOLD", "0.6"))
IMAGE_COVERAGE_THRESHOLD = 0.85


class DocType(str, Enum):
    DIGITAL = "digital"
    SCANNED = "scanned"
    MIXED = "mixed"


async def is_content_legible(content: str, page_count: int | None) -> bool:
    """Check whether paperless-ngx cached content is legible using an LLM.

    Sends a sample of the content to a small LLM and asks whether it
    represents readable, meaningful text. This catches OCR garbage that
    passes simple character-count heuristics.

    Returns True if the content is legible and usable.
    """
    if not content or not page_count or page_count == 0:
        return False

    avg_chars = len(content) / page_count
    if avg_chars < MIN_CHARS_PER_PAGE:
        return False

    # Sample: first ~500 chars from the content
    sample = content[:500].strip()
    if not sample:
        return False

    ollama_url = os.getenv("OLLAMA_URL", "http://localhost:11434")
    llm_model = os.getenv("LLM_MODEL", "gpt-oss:20b")

    prompt = (
        "You are a text quality checker. Look at the following text extracted "
        "from a document and determine if it is legible, meaningful text that "
        "a human can read and understand.\n\n"
        f"Text sample:\n---\n{sample}\n---\n\n"
        "Reply with ONLY 'yes' if the text is legible and meaningful, "
        "or 'no' if it is garbled, gibberish, or mostly unreadable."
    )

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                f"{ollama_url}/api/generate",
                json={"model": llm_model, "prompt": prompt, "stream": False},
            )
            resp.raise_for_status()
            answer = resp.json().get("response", "").strip().lower()
            legible = answer.startswith("yes")
            logger.info(
                "Legibility check: %s (LLM answered: %s)",
                "legible" if legible else "not legible", answer[:50],
            )
            return legible
    except Exception:
        logger.warning("Legibility check failed, assuming not legible")
        return False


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
