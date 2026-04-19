"""Phase 5E — Extraction tool: ExtractDocument.

Delegates PDF parsing to the configured PdfParser backend (default: LiteParse
service). Returns structured markdown + per-page content. Does NOT write to
vault — the agent composes Write/WriteFrontmatter calls separately.
"""

import logging
import os
from pathlib import Path

import httpx
from langchain_core.tools import tool
from langdetect import detect_langs
from langdetect.lang_detect_exception import LangDetectException

from extraction import get_parser
from ._vault import validate_vault_path

logger = logging.getLogger(__name__)

_extraction_cache: dict[str, dict] = {}

NON_ENGLISH_THRESHOLD = 0.90
MIN_CHARS_FOR_DETECTION = 50


def _is_english_page(text: str) -> bool:
    """Return True if the page text is likely English (or too short to classify)."""
    stripped = text.strip()
    if len(stripped) < MIN_CHARS_FOR_DETECTION:
        return True
    try:
        langs = detect_langs(stripped)
    except LangDetectException:
        return True
    for lang in langs:
        if lang.lang == "en":
            return True
    non_en_prob = sum(l.prob for l in langs if l.lang != "en")
    return non_en_prob < NON_ENGLISH_THRESHOLD


@tool
async def ExtractDocument(raw_path: str) -> dict:
    """Extract text from a PDF in the vault using the configured parser backend.

    Parses the PDF and returns markdown content with per-page breakdown.
    The parser auto-detects scanned pages and applies OCR when needed.
    Does NOT write results to the vault — use Write/WriteFrontmatter for that.

    Args:
        raw_path: Path to the PDF file, relative to vault root (e.g. 'raw/42-my-doc.pdf').

    Returns:
        Dict with text (full markdown), pages (list of {page_num, text}),
        page_count, and method (which backend was used).
    """
    abs_path = validate_vault_path(raw_path)

    if not abs_path.exists():
        raise FileNotFoundError(f"PDF not found: {raw_path}")
    if not abs_path.suffix.lower() == ".pdf":
        raise ValueError(f"Not a PDF file: {raw_path}")

    # Unload LLM from GPU to free VRAM for OCR
    ollama_url = os.getenv("OLLAMA_URL", "http://localhost:11434")
    llm_model = os.getenv("LLM_MODEL", "")
    if llm_model:
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                await client.post(
                    f"{ollama_url}/api/generate",
                    json={"model": llm_model, "keep_alive": 0},
                )
            logger.info("Unloaded %s from GPU for OCR", llm_model)
        except Exception:
            logger.warning("Failed to unload LLM, OCR may OOM on shared GPU")

    parser = get_parser()

    logger.info("Extracting %s via %s", raw_path, type(parser).__name__)
    result = await parser.parse(abs_path)
    logger.info(
        "Extracted %s — %d pages, %d chars, method=%s",
        raw_path,
        result.page_count,
        len(result.text),
        result.method,
    )

    all_pages = [{"page_num": p.page_num, "text": p.text} for p in result.pages]

    # Filter non-English pages for multilingual documents
    english_pages = [p for p in all_pages if _is_english_page(p["text"])]
    skipped = len(all_pages) - len(english_pages)

    if skipped > 0:
        skipped_nums = [p["page_num"] for p in all_pages if not _is_english_page(p["text"])]
        logger.info(
            "Filtered %d non-English page(s) from %s: %s",
            skipped, raw_path, skipped_nums,
        )
        filtered_text = "\n\n".join(p["text"] for p in english_pages)
    else:
        filtered_text = result.text

    result_dict = {
        "text": filtered_text,
        "pages": english_pages,
        "page_count": len(english_pages),
        "method": result.method,
        "pages_skipped": skipped,
    }

    _extraction_cache[raw_path] = result_dict
    return result_dict
