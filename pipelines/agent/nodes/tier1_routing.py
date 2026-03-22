"""Tier 1 document-level routing node — selects relevant documents via structured output.

Routes based on paperless search metadata (title, tags, type) + any already-indexed
document summaries. Does NOT eagerly download/extract all search hits — only the
selected documents get extracted downstream (lazy ingestion in tier2).
"""

import logging

from langchain_core.messages import HumanMessage, SystemMessage

from agent.llm import get_structured_llm
from agent.prompts.tier1 import TIER1_SYSTEM, TIER1_USER
from agent.schemas import Tier1Output
from agent.state import RetrievalState
from store.db import async_session
from store.document_store import DocumentStore

logger = logging.getLogger(__name__)


async def tier1_routing(state: RetrievalState) -> dict:
    """Route based on paperless metadata + indexed summaries. No eager downloads."""

    paperless_hits = state.get("paperless_hits", [])

    async with async_session() as session:
        store = DocumentStore(session)
        indexed_docs = await store.get_all_documents()
        indexed_by_id = {doc.doc_id: doc for doc in indexed_docs}

    # Build candidate list: combine indexed summaries with raw paperless metadata
    doc_lines = []
    for hit in paperless_hits:
        doc_id_str = str(hit["id"])
        indexed = indexed_by_id.get(doc_id_str)

        if indexed:
            # Already indexed — use the rich summary
            tags_str = ", ".join(indexed.tags) if indexed.tags else "none"
            doc_lines.append(
                f"- ID: {doc_id_str} | Title: {indexed.title} | Type: {indexed.doc_type or 'unknown'} "
                f"| Tags: {tags_str} | Correspondent: {indexed.correspondent or 'unknown'} "
                f"| Pages: {indexed.page_count}\n  Summary: {indexed.summary}"
            )
        else:
            # Not indexed yet — use paperless search metadata only
            doc_lines.append(
                f"- ID: {doc_id_str} | Title: {hit.get('title', 'unknown')} "
                f"| Tags: {hit.get('tags', [])} | Correspondent: {hit.get('correspondent', 'unknown')} "
                f"| Pages: {hit.get('page_count', '?')} "
                f"| Created: {hit.get('created', '?')}\n  Summary: (not yet indexed)"
            )

    # Also include any indexed docs not in the current hits (for broader context)
    hit_ids = {str(h["id"]) for h in paperless_hits}
    for doc in indexed_docs:
        if doc.doc_id not in hit_ids:
            tags_str = ", ".join(doc.tags) if doc.tags else "none"
            doc_lines.append(
                f"- ID: {doc.doc_id} | Title: {doc.title} | Type: {doc.doc_type or 'unknown'} "
                f"| Tags: {tags_str} | Pages: {doc.page_count}\n  Summary: {doc.summary}"
            )

    document_summaries = "\n".join(doc_lines) if doc_lines else "(no documents found)"

    # Structured LLM call
    structured_llm = get_structured_llm(Tier1Output)

    user_msg = TIER1_USER.format(
        query=state["query"],
        document_summaries=document_summaries,
    )

    try:
        result: Tier1Output = await structured_llm.ainvoke([
            SystemMessage(content=TIER1_SYSTEM),
            HumanMessage(content=user_msg),
        ])
    except Exception:
        logger.error("Tier1 structured LLM call failed, returning empty selection")
        return {
            "selected_doc_ids": [],
            "tier1_reasoning": "LLM call failed — no documents selected.",
            "reasoning_trace": [{"tier": 1, "error": "structured_output_failed"}],
        }

    selected_ids = [d.doc_id for d in result.selected_docs]

    return {
        "selected_doc_ids": selected_ids,
        "tier1_reasoning": result.reasoning,
        "reasoning_trace": [{
            "tier": 1,
            "reasoning": result.reasoning,
            "selected": [d.model_dump() for d in result.selected_docs],
        }],
    }
