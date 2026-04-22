"""Ingestion tool: IngestDocument.

Single tool call that handles the full mechanical ingestion workflow:
extract PDF, write vault files with page splitting, create/update entity
files, update wiki/index.md, and upsert the Postgres wiki_index.

The LLM provides judgment calls (entity, summary); this tool handles
all file I/O and database operations.
"""

import logging
import re
from datetime import datetime
from pathlib import Path

import yaml
from langchain_core.tools import tool

from extraction import get_parser
from store.db import async_session
from store.document_store import DocumentStore

from ._vault import get_vault_root, validate_vault_path, append_vault_log
from .extraction_tools import _extraction_cache

logger = logging.getLogger(__name__)

PAGE_SPLIT_THRESHOLD = 4


def _slugify(text: str) -> str:
    slug = text.lower().strip()
    slug = re.sub(r"[^a-z0-9]+", "-", slug)
    slug = slug.strip("-")
    return slug[:80]


def _build_frontmatter(
    metadata: dict,
    entity: str,
    summary: str,
    *,
    page: int | None = None,
    total_pages: int | None = None,
) -> str:
    fm = {
        "paperless_id": metadata["paperless_id"],
        "entity": entity,
        "doc_type": metadata.get("doc_type"),
        "correspondent": metadata.get("correspondent"),
        "created": metadata.get("created"),
        "tags": metadata.get("tags", []),
        "summary": summary,
        "raw_path": metadata["raw_path"],
    }
    if page is not None:
        fm["page"] = page
        fm["total_pages"] = total_pages
    fm = {k: v for k, v in fm.items() if v is not None}
    dumped = yaml.dump(fm, default_flow_style=False, sort_keys=False, allow_unicode=True)
    return f"---\n{dumped}---"


def _crude_summary(text: str, max_chars: int = 200) -> str:
    if not text or not text.strip():
        return ""
    snippet = text[:max_chars + 50].strip()
    for end_char in [".", "!", "?"]:
        idx = snippet.rfind(end_char, 0, max_chars)
        if idx > 0:
            return snippet[: idx + 1]
    return snippet[:max_chars].rstrip() + "..."


def _write_document_files(
    vault: Path,
    slug: str,
    metadata: dict,
    entity: str,
    summary: str,
    extraction: dict,
) -> tuple[str, int]:
    """Write wiki/documents/ files. Returns (wiki_path, files_written)."""
    docs_dir = vault / "wiki" / "documents"
    docs_dir.mkdir(parents=True, exist_ok=True)

    page_count = extraction["page_count"]
    pages = extraction["pages"]
    full_text = extraction["text"]
    files_written = 0

    if page_count < PAGE_SPLIT_THRESHOLD:
        wiki_path = f"wiki/documents/{slug}.md"
        fm = _build_frontmatter(metadata, entity, summary)
        content = f"{fm}\n\n{full_text}\n"
        (docs_dir / f"{slug}.md").write_text(content, encoding="utf-8")
        files_written = 1
    else:
        wiki_path = f"wiki/documents/{slug}-page-1.md"
        for page_info in pages:
            pnum = page_info["page_num"]
            page_text = page_info["text"]
            page_summary = _crude_summary(page_text) if pnum > 1 else summary
            fm = _build_frontmatter(
                metadata, entity, page_summary,
                page=pnum, total_pages=page_count,
            )
            content = f"{fm}\n\n{page_text}\n"
            (docs_dir / f"{slug}-page-{pnum}.md").write_text(content, encoding="utf-8")
            files_written += 1

    logger.info("Wrote %d document file(s) for %s", files_written, slug)
    return wiki_path, files_written


def _upsert_entity_file(vault: Path, entity: str, slug: str, doc_type: str | None) -> None:
    """Create or update wiki/entities/{entity-slug}.md with a backlink."""
    entities_dir = vault / "wiki" / "entities"
    entities_dir.mkdir(parents=True, exist_ok=True)

    entity_slug = _slugify(entity)
    entity_path = entities_dir / f"{entity_slug}.md"
    wikilink = f"[[{slug}]]"
    label = f"- {wikilink} — {doc_type or 'document'}"

    if entity_path.exists():
        existing = entity_path.read_text(encoding="utf-8")
        if wikilink in existing:
            return
        content = existing.rstrip("\n") + f"\n{label}\n"
    else:
        fm = yaml.dump(
            {"entity": entity},
            default_flow_style=False, sort_keys=False, allow_unicode=True,
        )
        content = f"---\n{fm}---\n\n## Documents\n\n{label}\n"

    entity_path.write_text(content, encoding="utf-8")
    logger.info("Upserted entity file: %s", entity_slug)


def _update_index(
    vault: Path,
    slug: str,
    entity: str,
    doc_type: str | None,
    summary: str,
    extraction: dict,
) -> None:
    """Insert an entry into wiki/index.md using hierarchical numbering.

    Format: {N}. Entity > {N}.{M} Doc Type > {N}.{M}.{K} [[slug]] — summary
    Finds or creates the entity section and doc-type subsection.
    """
    index_path = vault / "wiki" / "index.md"
    index_path.parent.mkdir(parents=True, exist_ok=True)

    if not index_path.exists():
        index_path.write_text("# Document Index\n\n", encoding="utf-8")

    content = index_path.read_text(encoding="utf-8")

    if f"[[{slug}]]" in content or f"[[{slug}-page-1]]" in content:
        return

    lines = content.split("\n")
    doc_type_label = doc_type or "Other"

    # Find existing entity section: pattern "N. Entity Name"
    entity_idx = None
    entity_num = None
    for i, line in enumerate(lines):
        m = re.match(r"^(\d+)\.\s+(.+)$", line)
        if m and m.group(2).strip().lower() == entity.lower():
            entity_idx = i
            entity_num = int(m.group(1))
            break

    if entity_idx is None:
        # Create new entity section — find max top-level number
        top_nums = [int(m.group(1)) for line in lines if (m := re.match(r"^(\d+)\.", line))]
        entity_num = max(top_nums, default=0) + 1
        entity_line = f"{entity_num}. {entity}"
        # Append at end
        while lines and lines[-1].strip() == "":
            lines.pop()
        lines.append(entity_line)
        entity_idx = len(lines) - 1

    # Find existing doc-type subsection under this entity: "  N.M Doc Type"
    doctype_idx = None
    doctype_num = None
    search_start = entity_idx + 1
    for i in range(search_start, len(lines)):
        line = lines[i]
        # Stop if we hit another top-level entity
        if re.match(r"^\d+\.\s", line):
            break
        m = re.match(rf"^\s+{entity_num}\.(\d+)\s+(.+)$", line)
        if m and m.group(2).strip().lower() == doc_type_label.lower():
            doctype_idx = i
            doctype_num = int(m.group(1))
            break

    if doctype_idx is None:
        # Create new doc-type subsection — find max M under this entity
        sub_nums = []
        for i in range(search_start, len(lines)):
            line = lines[i]
            if re.match(r"^\d+\.\s", line):
                break
            m = re.match(rf"^\s+{entity_num}\.(\d+)\s", line)
            if m:
                sub_nums.append(int(m.group(1)))
        doctype_num = max(sub_nums, default=0) + 1
        doctype_line = f"  {entity_num}.{doctype_num} {doc_type_label}"
        # Insert after entity line and any existing subsections
        insert_at = entity_idx + 1
        for i in range(search_start, len(lines)):
            if re.match(r"^\d+\.\s", lines[i]):
                break
            insert_at = i + 1
        lines.insert(insert_at, doctype_line)
        doctype_idx = insert_at

    # Find max K under this doc-type subsection
    entry_nums = []
    insert_at = doctype_idx + 1
    for i in range(doctype_idx + 1, len(lines)):
        line = lines[i]
        if re.match(r"^\d+\.\s", line) or re.match(rf"^\s+{entity_num}\.\d+\s", line):
            break
        m = re.match(rf"^\s+{entity_num}\.{doctype_num}\.(\d+)\s", line)
        if m:
            entry_nums.append(int(m.group(1)))
        insert_at = i + 1

    entry_num = max(entry_nums, default=0) + 1
    prefix = f"    {entity_num}.{doctype_num}.{entry_num}"

    page_count = extraction["page_count"]
    if page_count < PAGE_SPLIT_THRESHOLD:
        entry_line = f"{prefix} [[{slug}]] — {summary}"
        lines.insert(insert_at, entry_line)
    else:
        entry_lines = [f"{prefix} {extraction.get('title', slug)}"]
        for page_info in extraction["pages"]:
            pnum = page_info["page_num"]
            page_summary = _crude_summary(page_info["text"])
            entry_lines.append(f"      {pnum}. [[{slug}-page-{pnum}]] — {page_summary}")
        for j, el in enumerate(entry_lines):
            lines.insert(insert_at + j, el)

    index_path.write_text("\n".join(lines), encoding="utf-8")
    logger.info(
        "Updated wiki/index.md: %d.%d.%d %s",
        entity_num, doctype_num, entry_num, slug,
    )


@tool
async def IngestDocument(
    raw_path: str,
    paperless_metadata: dict,
    entity: str,
    summary: str,
) -> dict:
    """Ingest a downloaded PDF into the vault. Handles extraction, file writing,
    entity creation, index updates, and Postgres upsert in one call.

    Call this AFTER ExtractDocument — uses cached extraction results.
    The LLM provides entity and summary (judgment calls); this tool handles
    all mechanical file I/O.

    Args:
        raw_path: Path to the PDF (from DownloadPaperless), e.g. 'raw/546-doc.pdf'.
        paperless_metadata: Full result dict from DownloadPaperless (must include
            paperless_id, slug, title, raw_path, and optional correspondent,
            tags, doc_type, created, paperless_modified, page_count).
        entity: Primary entity name (person/org this document belongs to).
        summary: 1-2 sentence summary covering key facts (names, IDs, dates, amounts).

    Returns:
        Dict with ingested (bool), wiki_path, files_written, text (extracted content),
        and page_count.
    """
    vault = get_vault_root()
    abs_path = validate_vault_path(raw_path)

    if not abs_path.exists():
        raise FileNotFoundError(f"PDF not found: {raw_path}")

    slug = paperless_metadata.get("slug", "")
    if not slug:
        raise ValueError("paperless_metadata must include 'slug'")

    paperless_id = paperless_metadata.get("paperless_id")
    if not paperless_id:
        raise ValueError("paperless_metadata must include 'paperless_id'")

    if "raw_path" not in paperless_metadata:
        paperless_metadata["raw_path"] = raw_path

    # Use cached extraction or re-extract
    extraction = _extraction_cache.get(raw_path)
    if not extraction:
        logger.info("Cache miss for %s, re-extracting", raw_path)
        parser = get_parser()
        result = await parser.parse(abs_path)
        extraction = {
            "text": result.text,
            "pages": [{"page_num": p.page_num, "text": p.text} for p in result.pages],
            "page_count": result.page_count,
            "method": result.method,
        }
        _extraction_cache[raw_path] = extraction

    title = paperless_metadata.get("title", slug)

    # Step 1: Write document files
    wiki_path, files_written = _write_document_files(
        vault, slug, paperless_metadata, entity, summary, extraction,
    )

    # Step 2: Upsert entity file
    try:
        _upsert_entity_file(vault, entity, slug, paperless_metadata.get("doc_type"))
    except Exception:
        logger.exception("Failed to upsert entity file for %s", entity)

    # Step 3: Update wiki/index.md
    try:
        _update_index(vault, slug, entity, paperless_metadata.get("doc_type"), summary, extraction)
    except Exception:
        logger.exception("Failed to update wiki/index.md for %s", slug)

    # Step 4: Upsert Postgres wiki_index
    try:
        modified_dt = None
        pm = paperless_metadata.get("paperless_modified")
        if pm:
            modified_dt = datetime.fromisoformat(pm) if isinstance(pm, str) else pm

        async with async_session() as session:
            store = DocumentStore(session)
            await store.upsert_index(
                paperless_id=paperless_id,
                slug=slug,
                title=title,
                raw_path=raw_path,
                doc_type=paperless_metadata.get("doc_type"),
                correspondent=paperless_metadata.get("correspondent"),
                tags=paperless_metadata.get("tags"),
                entity=entity,
                wiki_path=wiki_path,
                page_count=extraction["page_count"],
                paperless_modified=modified_dt,
            )

        append_vault_log(
            paperless_id=paperless_id,
            operation="ingest",
            slug=slug,
            page_count=extraction["page_count"],
        )
    except Exception:
        logger.exception("Failed to upsert wiki_index for paperless_id=%d", paperless_id)

    # Step 5: Clean up raw PDF (re-downloadable from Paperless on demand)
    try:
        abs_path.unlink(missing_ok=True)
        _extraction_cache.pop(raw_path, None)
        logger.info("Cleaned up raw PDF: %s", raw_path)
    except Exception:
        logger.exception("Failed to clean up raw PDF: %s", raw_path)

    logger.info(
        "Ingested %s — %d files, wiki_path=%s",
        slug, files_written, wiki_path,
    )

    return {
        "ingested": True,
        "wiki_path": wiki_path,
        "files_written": files_written,
        "text": extraction["text"],
        "page_count": extraction["page_count"],
    }
