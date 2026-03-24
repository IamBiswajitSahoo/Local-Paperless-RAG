"""LangChain @tool functions — search_database, search_paperless, preview_document."""

import logging
import os
import time
from datetime import datetime

from langchain_core.tools import tool

from extraction.digital import extract_digital_pdf
from extraction.embedding import embed_text
from extraction.models import ExtractedPage
from extraction.router import DocType, classify_pdf, is_content_legible
from extraction.scanned import extract_scanned_pdf
from extraction.sectioner import build_sections
from extraction.vision import describe_images
from paperless.client import PaperlessClient
from store.db import async_session
from store.document_store import DocumentStore

logger = logging.getLogger(__name__)

# Cap tool result size to stay within context budget (~30k chars ≈ ~8.5k tokens)
MAX_TOOL_RESULT_CHARS = int(os.getenv("MAX_TOOL_RESULT_CHARS", "30000"))
# Documents with this many pages or fewer get full content inline
SMALL_DOC_THRESHOLD = int(os.getenv("SMALL_DOC_THRESHOLD", "5"))

# ── Metadata cache (TTL-based) ────────────────────────────────
_METADATA_CACHE_TTL = 300
_metadata_cache: dict[str, tuple[float, dict]] = {}


async def _get_metadata_maps(client: PaperlessClient) -> tuple[dict, dict, dict]:
    """Get tag/correspondent/type name maps, cached with TTL."""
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

    _metadata_cache["maps"] = (now, {
        "tags": tag_map, "correspondents": corr_map, "doc_types": dtype_map,
    })
    return tag_map, corr_map, dtype_map


def _get_paperless_client() -> PaperlessClient:
    return PaperlessClient(
        base_url=os.getenv("PAPERLESS_URL", ""),
        api_token=os.getenv("PAPERLESS_TOKEN", ""),
    )


def _parse_datetime(value: str | datetime | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(value)


async def _resolve_tag_names(client: PaperlessClient, tag_ids: list[int]) -> list[str]:
    if not tag_ids:
        return []
    names = []
    for tid in tag_ids:
        try:
            tag = await client.get_tag(tid)
            names.append(tag.name)
        except Exception:
            names.append(f"tag_{tid}")
    return names


def _truncate(text: str, max_chars: int = MAX_TOOL_RESULT_CHARS) -> str:
    """Truncate text to max_chars with a note."""
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + "\n\n[Content truncated due to size limit]"


# ── Tool 1: search_database ──────────────────────────────────


@tool
async def search_database(query: str) -> str:
    """Search already-indexed documents in the local database.
    Call this FIRST for any document query. Returns document metadata,
    summaries, and page content.

    Args:
        query: 2-3 keywords to search for (e.g. "aadhaar Biswajit", "property tax 25-26")

    Returns:
        Formatted text with document info and content. If no results found,
        you should call search_paperless next.
    """
    keywords = query.lower().split()

    async with async_session() as session:
        store = DocumentStore(session)
        matches = await store.search_documents(keywords, limit=5)

        if not matches:
            return "No documents found in the local database for this query. Call search_paperless to search the paperless-ngx server."

        results = []
        for doc, score in matches:
            parts = [
                f"## Document: {doc.title}",
                f"ID: {doc.doc_id} | Type: {doc.doc_type or 'N/A'} | Pages: {doc.page_count or '?'}",
                f"Tags: {', '.join(doc.tags or []) or 'none'} | Correspondent: {doc.correspondent or 'N/A'}",
                f"Scanned: {'yes' if doc.is_scanned else 'no'} | Relevance: {score}",
                f"Summary: {doc.summary}",
            ]

            # Include page content for small documents
            page_count = doc.page_count or 0
            if page_count <= SMALL_DOC_THRESHOLD:
                pages = await store.get_pages_for_doc(doc.doc_id)
                for page in pages:
                    parts.append(f"\n--- Page {page.page_num + 1} ---")
                    if page.text_content:
                        parts.append(page.text_content)
                    if page.image_descriptions:
                        for i, desc in enumerate(page.image_descriptions):
                            if desc:
                                parts.append(f"[Figure {i + 1}: {desc}]")
            else:
                # Large doc: show section summaries
                sections = await store.get_sections_for_doc(doc.doc_id)
                if sections:
                    parts.append("\nSections:")
                    for sec in sections:
                        parts.append(
                            f"  - {sec.label} (pages {sec.page_start + 1}-{sec.page_end + 1}): {sec.summary}"
                        )
                parts.append(f"\n(Large document with {page_count} pages. Content not fully loaded.)")

            results.append("\n".join(parts))

    return _truncate("\n\n---\n\n".join(results))


# ── Tool 2: search_paperless ─────────────────────────────────


@tool
async def search_paperless(query: str = "", download_id: int | None = None) -> str:
    """Search paperless-ngx for documents not yet in the local database.
    Call this when search_database returns no results.

    Two modes:
    - Search mode: call with query to find matching documents.
    - Download mode: call with download_id to download, extract, and index
      a specific document so its content becomes available.

    Args:
        query: Keywords to search for. Required for search mode, optional for download mode.
        download_id: Paperless document ID to download and index. When provided, skips search.

    Returns:
        Search results with metadata, or confirmation of download with content.
    """
    if not query and download_id is None:
        return "Please provide a query to search or a download_id to index a specific document."

    client = _get_paperless_client()
    try:
        if download_id is not None:
            return await _download_and_index(client, download_id)

        # Search mode
        tag_map, corr_map, dtype_map = await _get_metadata_maps(client)
        result = await client.search_documents(query, page_size=10)

        if not result.results:
            return "No documents found in paperless-ngx for this query."

        hits = []
        for doc in result.results:
            hits.append(
                f"- ID: {doc.id} | Title: {doc.title}\n"
                f"  Type: {dtype_map.get(doc.document_type, 'N/A')} | "
                f"Correspondent: {corr_map.get(doc.correspondent, 'N/A')}\n"
                f"  Tags: {', '.join(tag_map.get(t, str(t)) for t in doc.tags) or 'none'} | "
                f"Pages: {doc.page_count or '?'} | Created: {doc.created}"
            )

        header = f"Found {len(hits)} document(s) in paperless-ngx:\n\n"
        footer = (
            "\n\nTo index a document and read its content, call search_paperless "
            "again with download_id=<ID>."
        )
        return header + "\n\n".join(hits) + footer

    finally:
        await client.close()


async def _download_and_index(client: PaperlessClient, doc_id: int) -> str:
    """Download, extract, and index a document. Returns formatted content."""
    async with async_session() as session:
        store = DocumentStore(session)
        doc_id_str = str(doc_id)

        # Check if already indexed
        existing = await store.get_document(doc_id_str)
        if existing:
            # Already indexed — return its content directly
            return await _format_indexed_doc(store, existing)

        # Fetch metadata from paperless
        paperless_doc = await client.get_document(doc_id)
        content = paperless_doc.content or ""

        # Resolve names
        tag_names = await _resolve_tag_names(client, paperless_doc.tags)
        correspondent_name = None
        if paperless_doc.correspondent:
            try:
                c = await client.get_correspondent(paperless_doc.correspondent)
                correspondent_name = c.name
            except Exception:
                pass
        doc_type_name = None
        if paperless_doc.document_type:
            try:
                dt = await client.get_document_type(paperless_doc.document_type)
                doc_type_name = dt.name
            except Exception:
                pass

        # Always classify the PDF first
        pdf_bytes = await client.download_document(doc_id, original=True)
        overall_type, page_types = classify_pdf(pdf_bytes)
        is_scanned = overall_type in (DocType.SCANNED, DocType.MIXED)

        # Try paperless cached content if legible
        use_cache = False
        if content:
            use_cache = await is_content_legible(content, paperless_doc.page_count)

        if use_cache:
            logger.info("Document %d: using legible paperless cache", doc_id)
            pages_data = _split_paperless_content(content, paperless_doc.page_count or 1)
            page_texts = [p["text"] for p in pages_data]
        else:
            logger.info("Document %d: running %s extraction pipeline", doc_id, overall_type.value)
            if overall_type == DocType.DIGITAL:
                extracted = extract_digital_pdf(pdf_bytes)
            elif overall_type == DocType.SCANNED:
                extracted = await extract_scanned_pdf(pdf_bytes)
            else:
                extracted = await _extract_mixed_pdf(pdf_bytes, page_types)

            page_texts = []
            pages_data = []
            for p in extracted:
                img_descs = []
                if p.images:
                    img_descs = await describe_images(p.images)
                page_texts.append(p.text)
                pages_data.append({
                    "page_num": p.page_num,
                    "text": p.text,
                    "image_descriptions": img_descs,
                    "source": p.source,
                })

        # Build sections
        sections = await build_sections(page_texts, pages_data=pages_data)

        # Generate summary
        summary = await _generate_summary(paperless_doc.title, page_texts)

        # Store document
        await store.upsert_document(
            doc_id=doc_id_str,
            title=paperless_doc.title,
            summary=summary,
            doc_type=doc_type_name,
            tags=tag_names,
            correspondent=correspondent_name,
            page_count=paperless_doc.page_count,
            is_scanned=is_scanned,
            paperless_updated_at=_parse_datetime(paperless_doc.modified),
        )

        # Store sections with embeddings
        section_dicts = []
        for s in sections:
            sd = s.model_dump()
            sd["summary_embedding"] = await embed_text(s.summary) if s.summary else None
            section_dicts.append(sd)
        section_records = await store.upsert_sections(doc_id_str, section_dicts)

        # Build page→section mapping
        section_map = {}
        for sec in section_records:
            for pn in range(sec.page_start, sec.page_end + 1):
                section_map[pn] = sec.id

        # Store pages with embeddings
        for pd in pages_data:
            pn = pd.get("page_num", 0)
            page_text = pd.get("text", "")
            content_embedding = await embed_text(page_text) if page_text else None
            await store.upsert_page(
                doc_id=doc_id_str,
                page_num=pn,
                section_id=section_map.get(pn),
                text_content=page_text,
                image_descriptions=pd.get("image_descriptions"),
                source=pd.get("source", "digital"),
                content_embedding=content_embedding,
                commit=False,
            )
        await store.session.commit()

        # Check extraction quality
        extracted_text = " ".join(page_texts).strip()
        extraction_legible = True
        if extracted_text:
            extraction_legible = await is_content_legible(extracted_text, len(pages_data))

        # Return content
        doc = await store.get_document(doc_id_str)
        result = await _format_indexed_doc(store, doc)

        if not extraction_legible or not extracted_text:
            pipelines_url = os.getenv("PIPELINES_URL", "http://localhost:9099")
            preview_links = "\n".join(
                f"![Page {i + 1}]({pipelines_url}/preview/{doc_id}/{i})"
                for i in range(paperless_doc.page_count or len(pages_data))
            )
            result += (
                "\n\nWARNING: The extracted text may be illegible. "
                "Include these page preview images in your response so the user "
                "can view the document:\n" + preview_links
            )

        return result


async def _format_indexed_doc(store: DocumentStore, doc) -> str:
    """Format an indexed document with its page content for the LLM."""
    parts = [
        f"## Document: {doc.title}",
        f"ID: {doc.doc_id} | Type: {doc.doc_type or 'N/A'} | Pages: {doc.page_count or '?'}",
        f"Tags: {', '.join(doc.tags or []) or 'none'} | Correspondent: {doc.correspondent or 'N/A'}",
        f"Scanned: {'yes' if doc.is_scanned else 'no'}",
        f"Summary: {doc.summary}",
    ]

    page_count = doc.page_count or 0
    if page_count <= SMALL_DOC_THRESHOLD:
        pages = await store.get_pages_for_doc(doc.doc_id)
        for page in pages:
            parts.append(f"\n--- Page {page.page_num + 1} ---")
            if page.text_content:
                parts.append(page.text_content)
            if page.image_descriptions:
                for i, desc in enumerate(page.image_descriptions):
                    if desc:
                        parts.append(f"[Figure {i + 1}: {desc}]")
    else:
        sections = await store.get_sections_for_doc(doc.doc_id)
        if sections:
            parts.append("\nSections:")
            for sec in sections:
                parts.append(
                    f"  - {sec.label} (pages {sec.page_start + 1}-{sec.page_end + 1}): {sec.summary}"
                )
        parts.append(f"\n(Large document with {page_count} pages. Content not fully loaded.)")

    return _truncate("\n".join(parts))


# ── Tool 3: preview_document ─────────────────────────────────


@tool
async def preview_document(doc_id: int, pages: str = "all") -> str:
    """Get visual page previews for a document as inline images.
    Use this when extracted text is illegible or the user wants to SEE the document.

    Args:
        doc_id: The paperless-ngx document ID.
        pages: Which pages to preview. "all", "1-3", or "5". Defaults to "all". Max 10 pages.

    Returns:
        Markdown image links that render as inline images in the chat.
    """
    pipelines_url = os.getenv("PIPELINES_URL", "http://localhost:9099")

    # Determine total page count
    total_pages = None
    async with async_session() as session:
        store = DocumentStore(session)
        doc = await store.get_document(str(doc_id))
        if doc and doc.page_count:
            total_pages = doc.page_count

    if total_pages is None:
        # Fetch from paperless if not in local DB
        client = _get_paperless_client()
        try:
            paperless_doc = await client.get_document(doc_id)
            total_pages = paperless_doc.page_count or 1
        finally:
            await client.close()

    # Parse page spec
    page_nums = _parse_page_spec(pages, total_pages)

    # Cap at 10 pages
    if len(page_nums) > 10:
        page_nums = page_nums[:10]

    lines = [f"Preview of document {doc_id} ({len(page_nums)} page(s)):\n"]
    for pn in page_nums:
        # page_nums are 1-based, endpoint is 0-based
        lines.append(f"![Page {pn}]({pipelines_url}/preview/{doc_id}/{pn - 1})")

    return "\n".join(lines)


def _parse_page_spec(spec: str, total_pages: int) -> list[int]:
    """Parse a page spec like 'all', '1-3', '5' into a list of 1-based page numbers."""
    spec = spec.strip().lower()
    if spec == "all":
        return list(range(1, total_pages + 1))

    pages = set()
    for part in spec.split(","):
        part = part.strip()
        if "-" in part:
            start, end = part.split("-", 1)
            try:
                s, e = int(start.strip()), int(end.strip())
                pages.update(range(max(1, s), min(total_pages, e) + 1))
            except ValueError:
                pass
        else:
            try:
                p = int(part)
                if 1 <= p <= total_pages:
                    pages.add(p)
            except ValueError:
                pass

    return sorted(pages) if pages else list(range(1, total_pages + 1))


# ── Helpers ──────────────────────────────────────────────────


def _split_paperless_content(content: str, page_count: int) -> list[dict]:
    """Split paperless content evenly across estimated pages."""
    if page_count <= 1:
        return [{"page_num": 0, "text": content, "image_descriptions": [], "source": "paperless_cache"}]

    chars_per_page = len(content) // page_count
    pages = []
    for i in range(page_count):
        start = i * chars_per_page
        end = start + chars_per_page if i < page_count - 1 else len(content)
        pages.append({
            "page_num": i,
            "text": content[start:end],
            "image_descriptions": [],
            "source": "paperless_cache",
        })
    return pages


async def _extract_mixed_pdf(
    pdf_bytes: bytes, page_types: dict[int, DocType]
) -> list[ExtractedPage]:
    """Extract a mixed PDF page-by-page based on per-page classification."""
    import fitz
    from extraction.digital import extract_page_text, extract_page_images
    from extraction.scanned import ocr_page, _image_to_bytes, _is_diagram_page
    from pdf2image import convert_from_bytes

    ocr_dpi = int(os.getenv("OCR_DPI", "200"))
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    pil_images = convert_from_bytes(pdf_bytes, dpi=ocr_dpi)

    pages: list[ExtractedPage] = []
    for page_num in range(len(doc)):
        page = doc[page_num]
        ptype = page_types.get(page_num, DocType.DIGITAL)

        if ptype == DocType.DIGITAL:
            text = extract_page_text(page)
            images = extract_page_images(page, doc)
            source = "digital"
            is_diagram = False
        else:
            pil_img = pil_images[page_num]
            text = await ocr_page(pil_img)
            is_diagram = _is_diagram_page(pil_img)
            images = [_image_to_bytes(pil_img)]
            source = "ocr"

        pages.append(ExtractedPage(
            page_num=page_num, text=text, images=images,
            is_diagram=is_diagram, source=source,
        ))

    doc.close()
    return pages


async def _generate_summary(title: str, page_texts: list[str]) -> str:
    """Generate a ~150 token document summary via LLM."""
    import httpx

    ollama_url = os.getenv("OLLAMA_URL", "http://localhost:11434")
    llm_model = os.getenv("LLM_MODEL", "gpt-oss:20b")

    context = page_texts[0][:500] if page_texts else ""
    if len(page_texts) > 1:
        context += "\n...\n" + page_texts[-1][:500]

    prompt = (
        f"Summarize this document in 1-3 sentences for retrieval purposes.\n"
        f"Title: {title}\n"
        f"Content preview:\n{context}\n\n"
        f"Summary:"
    )

    try:
        async with httpx.AsyncClient(timeout=60.0) as http_client:
            resp = await http_client.post(
                f"{ollama_url}/api/generate",
                json={"model": llm_model, "prompt": prompt, "stream": False},
            )
            resp.raise_for_status()
            return resp.json().get("response", "").strip()
    except Exception:
        logger.warning("Failed to generate summary for %s, using title", title)
        return title
