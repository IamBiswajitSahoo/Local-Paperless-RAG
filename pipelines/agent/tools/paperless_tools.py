"""LangChain @tool decorated functions for paperless-ngx search and document extraction."""

import logging
import os
from datetime import datetime

from langchain_core.tools import tool

from paperless.client import PaperlessClient
from extraction.router import DocType, classify_from_paperless_content, classify_pdf
from extraction.digital import extract_digital_pdf
from extraction.scanned import extract_scanned_pdf
from extraction.vision import describe_images
from extraction.sectioner import build_sections
from store.db import async_session
from store.document_store import DocumentStore

logger = logging.getLogger(__name__)


def _get_paperless_client() -> PaperlessClient:
    return PaperlessClient(
        base_url=os.getenv("PAPERLESS_URL", ""),
        api_token=os.getenv("PAPERLESS_TOKEN", ""),
    )


@tool
async def ask_user(
    question: str,
    document_name: str | None = None,
    document_type: str | None = None,
    tags: list[str] | None = None,
    correspondent: str | None = None,
) -> dict:
    """Ask the user for more information to help find the right document.

    Call this tool when search results are empty or irrelevant after 2+ attempts.
    Pre-fill any fields you can guess from the query, leave others as None.
    The user will confirm or correct each field.

    Args:
        question: Brief explanation of why you need more info.
        document_name: Your best guess at the document name/title, or None.
        document_type: Your best guess at the type (e.g. "Invoice", "Bill", "Manual"), or None.
        tags: Any tags you think might apply, or None.
        correspondent: Your best guess at who sent/issued the document, or None.

    Returns:
        Dict with the user's confirmed/corrected values for each field.
    """
    # Placeholder — the graph intercepts this tool call via interrupt()
    return {}


@tool
async def search_local_index(query: str) -> list[dict]:
    """Search the local document index for already-indexed documents matching the query.

    ALWAYS call this FIRST before searching paperless-ngx. If relevant documents
    are found here, there is no need to call search_paperless.

    Results include a relevance score. Title matches are weighted 3x more than
    tag/summary matches. Only documents with score >= 2 are returned to avoid
    false positives from incidental keyword overlap.

    Args:
        query: Keywords to match against document titles and summaries.

    Returns:
        List of indexed documents with id, title, type, tags, summary, and page_count.
        Empty list if no strong matches found — you should then try search_paperless.
    """
    query_lower = query.lower()
    keywords = query_lower.split()

    async with async_session() as session:
        store = DocumentStore(session)
        all_docs = await store.get_all_documents()

    results = []
    for doc in all_docs:
        title_lower = (doc.title or "").lower()
        summary_lower = (doc.summary or "").lower()
        tags_lower = " ".join(doc.tags).lower() if doc.tags else ""

        # Title matches are the primary signal
        title_matches = sum(1 for kw in keywords if kw in title_lower)
        title_score = title_matches * 3
        summary_score = sum(1 for kw in keywords if kw in summary_lower)
        tag_score = sum(1 for kw in keywords if kw in tags_lower)
        total_score = title_score + summary_score + tag_score

        # Require at least one title keyword match to avoid tag-only false positives
        if title_matches >= 1 and total_score >= 2:
            results.append({
                "id": doc.doc_id,
                "title": doc.title,
                "type": doc.doc_type,
                "tags": doc.tags,
                "correspondent": doc.correspondent,
                "page_count": doc.page_count,
                "summary": doc.summary[:200],
                "relevance_score": total_score,
                "already_indexed": True,
            })

    results.sort(key=lambda x: x["relevance_score"], reverse=True)
    return results[:10]


@tool
async def search_paperless(query: str) -> list[dict]:
    """Search paperless-ngx for documents matching the query.

    Args:
        query: Natural language or keyword search query.

    Returns:
        List of document metadata dicts with id, title, tags, correspondent, etc.
        Names are resolved from IDs for tags, correspondents, and document types.
    """
    client = _get_paperless_client()
    try:
        # Build lookup caches for name resolution
        all_tags = await client.get_tags()
        tag_map = {t.id: t.name for t in all_tags}

        all_correspondents = await client.get_correspondents()
        corr_map = {c.id: c.name for c in all_correspondents}

        all_doc_types = await client.get_document_types()
        dtype_map = {dt.id: dt.name for dt in all_doc_types}

        result = await client.search_documents(query, page_size=10)
        hits = []
        for doc in result.results:
            hits.append({
                "id": doc.id,
                "title": doc.title,
                "correspondent": corr_map.get(doc.correspondent, doc.correspondent),
                "document_type": dtype_map.get(doc.document_type, doc.document_type),
                "tags": [tag_map.get(t, t) for t in doc.tags],
                "page_count": doc.page_count,
                "created": doc.created,
            })
        return hits
    finally:
        await client.close()


@tool
async def download_and_extract_document(doc_id: int) -> str:
    """Download a document from paperless-ngx and extract its content into the index.

    This ensures the document is available for the retrieval pipeline. If the
    document is already indexed, this is a no-op.

    Args:
        doc_id: The paperless-ngx document ID to download and index.

    Returns:
        Status message indicating what was done.
    """
    async with async_session() as session:
        store = DocumentStore(session)

        # Check if already indexed
        doc_id_str = str(doc_id)
        if await store.document_exists(doc_id_str):
            return f"Document {doc_id} is already indexed."

        client = _get_paperless_client()
        try:
            # Fetch metadata
            paperless_doc = await client.get_document(doc_id)
            content = paperless_doc.content or ""

            # Resolve tag/correspondent/type names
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

            # Fast path: use paperless content if sufficient
            fast_type = classify_from_paperless_content(content, paperless_doc.page_count)
            if fast_type == DocType.PAPERLESS_CACHE:
                pages_data = _split_paperless_content(content, paperless_doc.page_count or 1)
                page_texts = [p["text"] for p in pages_data]
            else:
                # Download PDF and extract
                pdf_bytes = await client.download_document(doc_id, original=True)
                overall_type, page_types = classify_pdf(pdf_bytes)

                if overall_type == DocType.DIGITAL:
                    extracted = extract_digital_pdf(pdf_bytes)
                    page_texts = []
                    pages_data = []
                    for p in extracted:
                        img_descs = await describe_images(p.images) if p.images else []
                        page_texts.append(p.text)
                        pages_data.append({
                            "page_num": p.page_num,
                            "text": p.text,
                            "image_descriptions": img_descs,
                            "source": "digital",
                        })
                elif overall_type == DocType.SCANNED:
                    extracted = await extract_scanned_pdf(pdf_bytes)
                    page_texts = []
                    pages_data = []
                    for p in extracted:
                        img_descs = []
                        if p.is_diagram:
                            descs = await describe_images([p.image_bytes])
                            img_descs = descs
                        page_texts.append(p.text)
                        pages_data.append({
                            "page_num": p.page_num,
                            "text": p.text,
                            "image_descriptions": img_descs,
                            "source": "ocr",
                        })
                else:  # MIXED
                    page_texts, pages_data = await _extract_mixed_pdf(pdf_bytes, page_types)

            # Build sections
            sections = await build_sections(page_texts)

            # Generate document summary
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
                is_scanned=(fast_type != DocType.PAPERLESS_CACHE),
                paperless_updated_at=_parse_datetime(paperless_doc.modified),
            )

            # Store sections
            section_records = await store.upsert_sections(
                doc_id_str,
                [s.to_dict() for s in sections],
            )

            # Build page→section mapping
            section_map = {}
            for sec in section_records:
                for pn in range(sec.page_start, sec.page_end + 1):
                    section_map[pn] = sec.id

            # Store pages
            for pd in pages_data:
                pn = pd.get("page_num", 0)
                await store.upsert_page(
                    doc_id=doc_id_str,
                    page_num=pn,
                    section_id=section_map.get(pn),
                    text_content=pd.get("text"),
                    image_descriptions=pd.get("image_descriptions"),
                    source=pd.get("source", "digital"),
                )

            return f"Document {doc_id} ({paperless_doc.title}) indexed: {len(pages_data)} pages, {len(sections)} sections."

        finally:
            await client.close()


# ── Helpers ──────────────────────────────────────────────────


def _parse_datetime(value: str | datetime | None) -> datetime | None:
    """Parse an ISO datetime string from the paperless API into a datetime object."""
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
    pdf_bytes: bytes, page_types: dict[int, "DocType"]
) -> tuple[list[str], list[dict]]:
    """Extract a mixed PDF page-by-page based on per-page classification."""
    import fitz
    from extraction.digital import extract_page_text, extract_page_images
    from extraction.scanned import ocr_page, _image_to_bytes, _is_diagram_page
    from extraction.vision import describe_images
    from pdf2image import convert_from_bytes

    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    ocr_dpi = int(os.getenv("OCR_DPI", "200"))
    pil_images = convert_from_bytes(pdf_bytes, dpi=ocr_dpi)

    page_texts = []
    pages_data = []

    for page_num in range(len(doc)):
        page = doc[page_num]
        ptype = page_types.get(page_num, DocType.DIGITAL)

        if ptype == DocType.DIGITAL:
            text = extract_page_text(page)
            images = extract_page_images(page, doc)
            img_descs = await describe_images(images) if images else []
            source = "digital"
        else:
            pil_img = pil_images[page_num]
            text = await ocr_page(pil_img)
            is_diagram = _is_diagram_page(pil_img)
            img_descs = []
            if is_diagram:
                img_descs = await describe_images([_image_to_bytes(pil_img)])
            source = "ocr"

        page_texts.append(text)
        pages_data.append({
            "page_num": page_num,
            "text": text,
            "image_descriptions": img_descs,
            "source": source,
        })

    doc.close()
    return page_texts, pages_data


async def _generate_summary(title: str, page_texts: list[str]) -> str:
    """Generate a ~150 token document summary via LLM."""
    import httpx

    ollama_url = os.getenv("OLLAMA_URL", "http://localhost:11434")
    llm_model = os.getenv("LLM_MODEL", "gpt-oss:20b")

    # Use first and last page content for summary context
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
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(
                f"{ollama_url}/api/generate",
                json={"model": llm_model, "prompt": prompt, "stream": False},
            )
            resp.raise_for_status()
            return resp.json().get("response", "").strip()
    except Exception:
        logger.warning("Failed to generate summary for %s, using title", title)
        return title
