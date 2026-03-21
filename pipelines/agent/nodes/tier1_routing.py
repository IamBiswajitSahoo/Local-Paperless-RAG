"""Tier 1 document-level routing node — selects relevant documents via structured output."""

import logging
import os

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_ollama import ChatOllama

from agent.prompts.tier1 import TIER1_SYSTEM, TIER1_USER
from agent.schemas import Tier1Output
from agent.state import RetrievalState
from agent.tools.paperless_tools import download_and_extract_document
from store.db import async_session
from store.document_store import DocumentStore

logger = logging.getLogger(__name__)

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
LLM_MODEL = os.getenv("LLM_MODEL", "gpt-oss:20b")


async def tier1_routing(state: RetrievalState) -> dict:
    """Load document summaries, run structured LLM selection, return selected doc IDs."""

    # Collect paperless hit IDs from the search phase messages
    paperless_hits = state.get("paperless_hits", [])
    hit_doc_ids = {str(h["id"]) for h in paperless_hits}

    async with async_session() as session:
        store = DocumentStore(session)

        # Lazy ingestion: ensure all hits are indexed
        for hit in paperless_hits:
            doc_id_str = str(hit["id"])
            if not await store.document_exists(doc_id_str):
                logger.info("Lazy-indexing document %s", hit["id"])
                await download_and_extract_document.ainvoke({"doc_id": hit["id"]})

        # Load all document summaries (lightweight)
        all_docs = await store.get_all_documents()

    # Build summary text for the LLM — prioritize hits but include all for context
    doc_lines = []
    for doc in all_docs:
        marker = " [SEARCH HIT]" if doc.doc_id in hit_doc_ids else ""
        tags_str = ", ".join(doc.tags) if doc.tags else "none"
        doc_lines.append(
            f"- ID: {doc.doc_id} | Title: {doc.title} | Type: {doc.doc_type or 'unknown'} "
            f"| Tags: {tags_str} | Correspondent: {doc.correspondent or 'unknown'} "
            f"| Pages: {doc.page_count}{marker}\n  Summary: {doc.summary}"
        )

    document_summaries = "\n".join(doc_lines)

    # Structured LLM call
    llm = ChatOllama(base_url=OLLAMA_URL, model=LLM_MODEL, temperature=0)
    structured_llm = llm.with_structured_output(Tier1Output, method="json_schema")

    user_msg = TIER1_USER.format(
        query=state["query"],
        document_summaries=document_summaries,
    )

    result: Tier1Output = await structured_llm.ainvoke([
        SystemMessage(content=TIER1_SYSTEM),
        HumanMessage(content=user_msg),
    ])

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
