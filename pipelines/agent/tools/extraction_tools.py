"""Phase 5E — Extraction tool: ExtractDocument.

Delegates PDF parsing to the configured PdfParser backend (default: LiteParse
service). Returns structured markdown + per-page content. Does NOT write to
vault — the agent composes Write/WriteFrontmatter calls separately.
"""

import logging
from pathlib import Path

from langchain_core.tools import tool

from ...extraction import get_parser
from ._vault import validate_vault_path

logger = logging.getLogger(__name__)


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

    return {
        "text": result.text,
        "pages": [{"page_num": p.page_num, "text": p.text} for p in result.pages],
        "page_count": result.page_count,
        "method": result.method,
    }
