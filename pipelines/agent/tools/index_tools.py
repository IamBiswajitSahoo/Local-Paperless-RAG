"""Phase 5C — Index tools: SearchIndex, UpsertIndex, DeleteIndex.

Thin agent-facing wrappers over store.document_store, providing Postgres
wiki_index operations as LangGraph @tool functions. These tools let the
agent check whether a document has been ingested, register new entries,
and remove documents from the index.

SearchIndex falls back to parsing vault/wiki/index.md when the database
returns no results (e.g. after a DB reset while vault files still exist).
"""

import logging
import re
from datetime import datetime

from langchain_core.tools import tool

from store.db import async_session
from store.document_store import DocumentStore

from ._vault import append_vault_log, get_vault_root

logger = logging.getLogger(__name__)


# ── Helpers ────────────────────────────────────────────────────────


def _wiki_index_to_dict(row, score: int | None = None) -> dict:
    """Convert a WikiIndex ORM row to a plain dict for tool output."""
    d = {
        "paperless_id": row.paperless_id,
        "slug": row.slug,
        "title": row.title,
        "doc_type": row.doc_type,
        "correspondent": row.correspondent,
        "tags": row.tags or [],
        "entity": row.entity,
        "wiki_path": row.wiki_path,
        "page_count": row.page_count,
    }
    if score is not None:
        d["score"] = score
    return d


# ── index.md fallback ─────────────────────────────────────────────

_ENTITY_RE = re.compile(r"^\d+\.\s+(.+)$")
_DOCTYPE_RE = re.compile(r"^\s+\d+\.\d+\s+(.+)$")
_DOC_RE = re.compile(r"^\s+\d+\.\d+\.\d+\s+\[\[(.+?)\]\]\s*—\s*(.+)$")


def _parse_index_md() -> list[dict]:
    """Parse vault/wiki/index.md into a list of entry dicts."""
    index_path = get_vault_root() / "wiki" / "index.md"
    if not index_path.exists():
        return []

    entries = []
    current_entity = ""
    current_doc_type = ""

    for line in index_path.read_text(encoding="utf-8").splitlines():
        m = _ENTITY_RE.match(line)
        if m:
            current_entity = m.group(1).strip()
            continue
        m = _DOCTYPE_RE.match(line)
        if m:
            current_doc_type = m.group(1).strip()
            continue
        m = _DOC_RE.match(line)
        if m:
            slug = m.group(1).strip()
            summary = m.group(2).strip()
            entries.append({
                "slug": slug,
                "entity": current_entity,
                "doc_type": current_doc_type,
                "wiki_path": f"wiki/documents/{slug}.md",
                "summary": summary,
                "source": "index.md",
            })

    return entries


def _search_index_md(keywords: list[str]) -> list[dict]:
    """Score index.md entries against keywords, return matches."""
    entries = _parse_index_md()
    if not entries:
        return []

    scored = []
    for entry in entries:
        score = 0
        searchable = (
            f"{entry['entity']} {entry['slug']} {entry['doc_type']} {entry['summary']}"
        ).lower()
        for kw in keywords:
            if kw.lower() in searchable:
                score += 5
        if score > 0:
            entry["score"] = score
            scored.append((score, entry))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [e for _, e in scored[:10]]


# ── SearchIndex ────────────────────────────────────────────────────


@tool
async def SearchIndex(
    query: str | None = None,
    paperless_id: int | None = None,
) -> dict:
    """Search the wiki_index for ingested documents.

    Two modes:
    - Query mode: pass `query` for ILIKE weighted search across title (3x),
      correspondent (2x), and tags (1x). Returns ranked results.
    - ID mode: pass `paperless_id` for exact lookup. Returns single result
      or empty list.

    Falls back to vault/wiki/index.md when the database returns no results.
    At least one of query or paperless_id must be provided.

    Args:
        query: Free-text search keywords (split on whitespace).
        paperless_id: Exact paperless-ngx document ID to look up.

    Returns:
        Dict with results (list of index entries) and count.
    """
    if not query and paperless_id is None:
        raise ValueError("Provide at least one of 'query' or 'paperless_id'.")

    async with async_session() as session:
        store = DocumentStore(session)

        if paperless_id is not None:
            row = await store.get_by_paperless_id(paperless_id)
            results = [_wiki_index_to_dict(row)] if row else []
            return {"results": results, "count": len(results)}

        keywords = query.split()
        rows = await store.search_index(keywords)
        results = [_wiki_index_to_dict(row, score=score) for row, score in rows]

    if not results and keywords:
        results = _search_index_md(keywords)
        if results:
            logger.info("SearchIndex: DB empty, found %d matches in index.md", len(results))

    return {"results": results, "count": len(results)}


# ── UpsertIndex ────────────────────────────────────────────────────


@tool
async def UpsertIndex(
    paperless_id: int,
    slug: str,
    title: str,
    raw_path: str,
    correspondent: str | None = None,
    tags: list[str] | None = None,
    doc_type: str | None = None,
    entity: str | None = None,
    wiki_path: str | None = None,
    page_count: int | None = None,
    paperless_modified: str | None = None,
) -> dict:
    """Insert or update a wiki_index entry for an ingested document.

    Call this after writing the document markdown to the vault. If an entry
    with the same paperless_id already exists, it is updated.

    Args:
        paperless_id: Paperless-ngx document ID (primary key).
        slug: Kebab-case slug for file naming.
        title: Document title.
        raw_path: Path to the raw PDF (relative to vault root).
        correspondent: Document correspondent/sender.
        tags: List of tag strings.
        doc_type: Document type classification.
        entity: Primary entity (person/org) the document belongs to.
        wiki_path: Path to the wiki markdown (relative to vault root).
        page_count: Number of pages in the document.
        paperless_modified: ISO-format datetime of last paperless-ngx modification.

    Returns:
        Dict with success (bool) and action ('insert' or 'update').
    """
    modified_dt: datetime | None = None
    if paperless_modified:
        modified_dt = datetime.fromisoformat(paperless_modified)

    async with async_session() as session:
        store = DocumentStore(session)
        action = await store.upsert_index(
            paperless_id=paperless_id,
            slug=slug,
            title=title,
            raw_path=raw_path,
            doc_type=doc_type,
            correspondent=correspondent,
            tags=tags,
            entity=entity,
            wiki_path=wiki_path,
            page_count=page_count,
            paperless_modified=modified_dt,
        )

    try:
        append_vault_log(
            paperless_id=paperless_id,
            operation="ingest" if action == "insert" else "update",
            slug=slug,
            page_count=page_count or 0,
        )
    except Exception:
        logger.exception("Failed to append vault log for paperless_id=%d", paperless_id)

    return {"success": True, "action": action}


# ── DeleteIndex ────────────────────────────────────────────────────


@tool
async def DeleteIndex(paperless_id: int) -> dict:
    """Remove a document from the wiki_index by its paperless-ngx ID.

    This only removes the database index entry. The agent should separately
    delete the vault files (raw PDF + wiki markdown) if a full purge is
    intended.

    Args:
        paperless_id: Paperless-ngx document ID to remove.

    Returns:
        Dict with success (bool) and found (bool — whether a row existed).
    """
    async with async_session() as session:
        store = DocumentStore(session)
        found = await store.delete_by_paperless_id(paperless_id)

    return {"success": True, "found": found}
