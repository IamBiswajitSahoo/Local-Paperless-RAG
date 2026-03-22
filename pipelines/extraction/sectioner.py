"""Page grouping / TOC-based sectioning for documents.

Priority order:
1. TOC detection — check first 3 pages for table of contents entries
2. Boundary detection — ask LLM to identify section starts from page previews
3. Fixed groups — fallback: group every N pages with LLM-generated summaries
"""

import logging
import os
import re

import httpx

from .models import SectionInfo

logger = logging.getLogger(__name__)

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
LLM_MODEL = os.getenv("LLM_MODEL", "gpt-oss:20b")
SECTION_GROUP_SIZE = int(os.getenv("SECTION_GROUP_SIZE", "5"))


# ── Strategy 1: TOC Detection ───────────────────────────────


_TOC_PATTERNS = [
    re.compile(r"^(.+?)\s*\.{2,}\s*(\d+)\s*$", re.MULTILINE),  # "Chapter 1 .... 5"
    re.compile(r"^(.+?)\s{2,}(\d+)\s*$", re.MULTILINE),  # "Chapter 1     5"
    re.compile(r"^(\d+[\.\)]\s+.+?)\s+(\d+)\s*$", re.MULTILINE),  # "1. Introduction  3"
]


def detect_toc(page_texts: list[str], max_pages: int = 3) -> list[SectionInfo] | None:
    """Try to extract a table of contents from the first few pages.

    Returns a list of SectionInfo if TOC found, None otherwise.
    """
    toc_text = "\n".join(page_texts[:max_pages])
    entries: list[tuple[str, int]] = []

    for pattern in _TOC_PATTERNS:
        matches = pattern.findall(toc_text)
        if len(matches) >= 3:  # Need at least 3 entries to consider it a TOC
            for label, page_str in matches:
                try:
                    page_num = int(page_str) - 1  # Convert to 0-indexed
                    entries.append((label.strip(), page_num))
                except ValueError:
                    continue
            break

    if len(entries) < 3:
        return None

    # Sort by page number and build sections
    entries.sort(key=lambda e: e[1])
    total_pages = len(page_texts)

    # Validate: discard entries with page numbers outside the valid range
    entries = [(label, pn) for label, pn in entries if 0 <= pn < total_pages]
    if len(entries) < 3:
        return None

    sections: list[SectionInfo] = []
    for i, (label, start_page) in enumerate(entries):
        end_page = entries[i + 1][1] - 1 if i + 1 < len(entries) else total_pages - 1
        end_page = min(end_page, total_pages - 1)
        sections.append(SectionInfo(label=label, page_start=start_page, page_end=end_page))

    return sections


# ── Strategy 2: LLM Boundary Detection ──────────────────────


async def detect_boundaries_llm(page_texts: list[str]) -> list[SectionInfo] | None:
    """Ask LLM to identify logical section boundaries from page previews."""
    previews = []
    for i, text in enumerate(page_texts):
        preview = text[:200].replace("\n", " ").strip()
        if preview:
            previews.append(f"Page {i}: {preview}")

    if len(previews) < 3:
        return None

    prompt = (
        "Given these page previews from a document, identify the logical sections. "
        "Return ONLY a list of sections in this exact format, one per line:\n"
        "SECTION: <label> | START: <page_num> | END: <page_num>\n\n"
        "Page previews:\n" + "\n".join(previews)
    )

    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(
                f"{OLLAMA_URL}/api/generate",
                json={"model": LLM_MODEL, "prompt": prompt, "stream": False},
            )
            resp.raise_for_status()
            output = resp.json().get("response", "")

        sections = _parse_boundary_output(output, len(page_texts))
        return sections if len(sections) >= 2 else None

    except Exception:
        logger.warning("LLM boundary detection failed, falling back to fixed groups")
        return None


def _parse_boundary_output(output: str, total_pages: int) -> list[SectionInfo]:
    """Parse LLM boundary detection output, validating page numbers are in range."""
    pattern = re.compile(r"SECTION:\s*(.+?)\s*\|\s*START:\s*(\d+)\s*\|\s*END:\s*(\d+)")
    sections: list[SectionInfo] = []

    for match in pattern.finditer(output):
        label = match.group(1).strip()
        start = int(match.group(2))
        end = int(match.group(3))

        # Discard entries with page numbers outside the valid range
        if start >= total_pages or end >= total_pages or start < 0 or end < 0:
            continue

        end = min(end, total_pages - 1)
        sections.append(SectionInfo(label=label, page_start=start, page_end=end))

    return sections


# ── Strategy 3: Fixed Groups (Fallback) ─────────────────────


async def fixed_group_sections(page_texts: list[str]) -> list[SectionInfo]:
    """Fallback: group every N pages and generate a summary per group via LLM."""
    total_pages = len(page_texts)
    sections: list[SectionInfo] = []

    for start in range(0, total_pages, SECTION_GROUP_SIZE):
        end = min(start + SECTION_GROUP_SIZE - 1, total_pages - 1)
        group_text = "\n".join(page_texts[start : end + 1])[:1000]

        summary = await _summarize_group(group_text, start, end)
        label = f"Pages {start + 1}–{end + 1}"

        sections.append(SectionInfo(label=label, page_start=start, page_end=end, summary=summary))

    return sections


async def _summarize_group(text: str, start: int, end: int, image_context: str = "") -> str:
    """Generate a 1-2 sentence summary for a page group."""
    if not text.strip() and not image_context:
        return f"Pages {start + 1}–{end + 1} (no extractable text)"

    prompt = (
        "Summarize the following document excerpt in 1-2 sentences. "
        "Focus on the main topics covered.\n\n"
        f"Pages {start + 1}–{end + 1}:\n{text}"
    )
    if image_context:
        prompt += f"\n\nImages/diagrams found in these pages:\n{image_context}"

    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(
                f"{OLLAMA_URL}/api/generate",
                json={"model": LLM_MODEL, "prompt": prompt, "stream": False},
            )
            resp.raise_for_status()
            return resp.json().get("response", "").strip()
    except Exception:
        logger.warning("Failed to summarize pages %d–%d", start + 1, end + 1)
        return f"Pages {start + 1}–{end + 1}"


async def _fill_missing_summaries(
    sections: list[SectionInfo],
    page_texts: list[str],
    pages_data: list[dict] | None = None,
) -> None:
    """Generate summaries for sections, including image descriptions when available."""
    for section in sections:
        if not section.summary:
            group_text = "\n".join(page_texts[section.page_start : section.page_end + 1])[:1000]

            # Collect image descriptions from pages in this section's range
            image_context = ""
            if pages_data:
                img_parts = []
                for pd in pages_data:
                    pn = pd.get("page_num", -1)
                    if section.page_start <= pn <= section.page_end:
                        for desc in pd.get("image_descriptions", []):
                            if desc:
                                img_parts.append(f"Page {pn + 1}: {desc}")
                if img_parts:
                    image_context = "\n".join(img_parts[:10])  # Cap at 10 descriptions

            section.summary = await _summarize_group(
                group_text, section.page_start, section.page_end, image_context
            )


# ── Main Sectioning Entrypoint ───────────────────────────────


async def build_sections(
    page_texts: list[str],
    pages_data: list[dict] | None = None,
) -> list[SectionInfo]:
    """Build sections using the priority strategy: TOC → LLM boundaries → fixed groups.

    Args:
        page_texts: Extracted text per page (0-indexed).
        pages_data: Optional page data dicts with image_descriptions for enriched summaries.
    """
    total_pages = len(page_texts)

    # Short-circuit: single-page or very small documents don't need sectioning
    if total_pages <= 2:
        summary = page_texts[0][:200].strip() if page_texts else ""
        return [SectionInfo(
            label=f"Full document ({total_pages} page{'s' if total_pages > 1 else ''})",
            page_start=0,
            page_end=total_pages - 1,
            summary=summary,
        )]

    # Strategy 1: TOC
    toc_sections = detect_toc(page_texts)
    if toc_sections:
        logger.info("Sectioning via TOC detection: %d sections", len(toc_sections))
        await _fill_missing_summaries(toc_sections, page_texts, pages_data)
        return toc_sections

    # Strategy 2: LLM boundary detection
    boundary_sections = await detect_boundaries_llm(page_texts)
    if boundary_sections:
        logger.info("Sectioning via LLM boundary detection: %d sections", len(boundary_sections))
        await _fill_missing_summaries(boundary_sections, page_texts, pages_data)
        return boundary_sections

    # Strategy 3: Fixed groups
    fixed_sections = await fixed_group_sections(page_texts)
    logger.info("Sectioning via fixed groups: %d sections", len(fixed_sections))
    return fixed_sections
