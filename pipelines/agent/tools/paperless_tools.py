"""Paperless tools: SearchPaperless, DownloadPaperless, PreviewDocument.

Thin agent-facing wrappers over paperless.client.PaperlessClient.
SearchPaperless resolves tag/correspondent/doc_type IDs to human-readable
names via a TTL-based metadata cache.  DownloadPaperless saves the PDF to
$VAULT_ROOT/raw/{id}-{slug}.pdf and returns metadata for downstream tools.
PreviewDocument returns inline markdown image URLs for Open WebUI rendering.
"""

import logging
import os
import re
import time

from langchain_core.tools import tool

from agent.context import get_preview_base_url
from paperless.client import PaperlessClient
from preview_auth import sign_preview
from ._vault import get_vault_root, to_vault_relative

logger = logging.getLogger(__name__)

_METADATA_CACHE_TTL = 300  # seconds
_metadata_cache: dict[str, tuple[float, dict]] = {}


# ── Internal helpers ──────────────────────────────────────────────


def _get_paperless_client() -> PaperlessClient:
    url = os.getenv("PAPERLESS_URL", "")
    token = os.getenv("PAPERLESS_TOKEN", "")
    if not url or not token:
        raise RuntimeError(
            "PAPERLESS_URL and PAPERLESS_TOKEN environment variables must be set"
        )
    return PaperlessClient(base_url=url, api_token=token)


async def _get_metadata_maps(
    client: PaperlessClient,
) -> tuple[dict[int, str], dict[int, str], dict[int, str]]:
    """Return (tag_map, correspondent_map, doc_type_map), cached with TTL."""
    now = time.monotonic()
    cached = _metadata_cache.get("maps")
    if cached and (now - cached[0]) < _METADATA_CACHE_TTL:
        maps = cached[1]
        return maps["tags"], maps["correspondents"], maps["doc_types"]

    all_tags = await client.get_tags()
    tag_map = {t.id: t.name for t in all_tags}
    all_correspondents = await client.get_correspondents()
    corr_map = {c.id: c.name for c in all_correspondents}
    all_doc_types = await client.get_document_types()
    dtype_map = {dt.id: dt.name for dt in all_doc_types}

    _metadata_cache["maps"] = (
        now,
        {"tags": tag_map, "correspondents": corr_map, "doc_types": dtype_map},
    )
    return tag_map, corr_map, dtype_map


def _slugify(title: str) -> str:
    """Convert a document title to a kebab-case slug."""
    slug = title.lower()
    slug = re.sub(r"[^\w\s-]", "", slug)
    slug = re.sub(r"[\s_]+", "-", slug)
    slug = re.sub(r"-{2,}", "-", slug)
    return slug.strip("-")[:80]


# ── SearchPaperless ──────────────────────────────────────────────


@tool
async def SearchPaperless(query: str, limit: int = 10) -> dict:
    """Search paperless-ngx for documents by full-text query.

    Returns document metadata with resolved human-readable names for
    tags, correspondent, and document type. Use this when SearchIndex
    returns no results and you need to find documents that haven't
    been ingested into the vault yet.

    Args:
        query: Full-text search query.
        limit: Maximum number of results (default 10, max 25).

    Returns:
        Dict with results (list of document hits) and count.
    """
    if not query.strip():
        raise ValueError("query must not be empty")

    limit = min(max(limit, 1), 25)

    client = _get_paperless_client()
    try:
        tag_map, corr_map, dtype_map = await _get_metadata_maps(client)
        response = await client.search_documents(query, page_size=limit)

        results = []
        for doc in response.results:
            results.append({
                "id": doc.id,
                "title": doc.title,
                "correspondent": corr_map.get(doc.correspondent) if doc.correspondent else None,
                "tags": [tag_map.get(t, f"tag_{t}") for t in doc.tags],
                "doc_type": dtype_map.get(doc.document_type) if doc.document_type else None,
                "created": doc.created,
                "page_count": doc.page_count,
            })

        return {"results": results, "count": len(results)}
    finally:
        await client.close()


# ── DownloadPaperless ────────────────────────────────────────────


@tool
async def DownloadPaperless(paperless_id: int, force: bool = False) -> dict:
    """Download a PDF from paperless-ngx into the vault raw directory.

    Saves the file to $VAULT_ROOT/raw/{paperless_id}-{slug}.pdf.
    Idempotent by default — skips download if the file already exists
    unless force=True.

    Args:
        paperless_id: Paperless-ngx document ID to download.
        force: Re-download even if the file already exists. Default False.

    Returns:
        Dict with raw_path, slug, title, correspondent, tags, doc_type,
        created, paperless_modified, page_count, and already_present flag.
    """
    client = _get_paperless_client()
    try:
        doc = await client.get_document(paperless_id)
        tag_map, corr_map, dtype_map = await _get_metadata_maps(client)

        slug = _slugify(doc.title)
        filename = f"{paperless_id}-{slug}.pdf"
        raw_dir = get_vault_root() / "raw"
        raw_dir.mkdir(parents=True, exist_ok=True)
        dest = raw_dir / filename

        already_present = dest.exists()
        if already_present and not force:
            logger.info("Document %d already downloaded at %s", paperless_id, dest)
        else:
            pdf_bytes = await client.download_document(paperless_id, original=True)
            dest.write_bytes(pdf_bytes)
            logger.info(
                "Downloaded document %d (%d bytes) to %s",
                paperless_id,
                len(pdf_bytes),
                dest,
            )

        raw_path = to_vault_relative(dest)
        correspondent = (
            corr_map.get(doc.correspondent) if doc.correspondent else None
        )
        doc_type = (
            dtype_map.get(doc.document_type) if doc.document_type else None
        )
        tags = [tag_map.get(t, f"tag_{t}") for t in doc.tags]

        return {
            "raw_path": raw_path,
            "slug": slug,
            "title": doc.title,
            "correspondent": correspondent,
            "tags": tags,
            "doc_type": doc_type,
            "created": doc.created,
            "paperless_modified": doc.modified,
            "page_count": doc.page_count,
            "already_present": already_present and not force,
        }
    finally:
        await client.close()


# ── PreviewDocument ─────────────────────────────────────────────


@tool
async def PreviewDocument(doc_id: int, page_num: int = 0) -> dict:
    """Return an inline markdown image URL for a document page.

    The image is served by the existing GET /preview/{doc_id}/{page_num}
    endpoint — this tool just constructs the URL and markdown tag.
    Use this to show document pages inline in the chat. Links are signed and
    expire after an hour: copy the markdown exactly, and call this tool again
    instead of reusing a link from earlier in the conversation.

    Args:
        doc_id: Paperless-ngx document ID.
        page_num: Page number to preview (0-indexed, default 0).

    Returns:
        Dict with url and markdown (ready to render in Open WebUI).
    """
    if page_num < 0:
        raise ValueError("page_num must be >= 0")

    base_url = get_preview_base_url()
    url = f"{base_url}/preview/{doc_id}/{page_num}?{sign_preview(doc_id, page_num)}"
    markdown = f"![Page {page_num} of document {doc_id}]({url})"

    return {"url": url, "markdown": markdown}
