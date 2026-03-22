"""Tier 2 section-level navigation node — selects relevant sections via structured output."""

import logging

from langchain_core.messages import HumanMessage, SystemMessage

from agent.llm import get_structured_llm
from agent.prompts.tier2 import TIER2_SYSTEM, TIER2_USER
from agent.schemas import Tier2Output
from agent.state import RetrievalState
from agent.tools.paperless_tools import download_and_extract_document
from extraction.sectioner import build_sections
from store.db import async_session
from store.document_store import DocumentStore

logger = logging.getLogger(__name__)


async def tier2_navigation(state: RetrievalState) -> dict:
    """For each selected doc, load sections and let LLM choose the relevant ones."""

    selected_doc_ids = state.get("selected_doc_ids", [])
    all_selected_section_ids: list[str] = []
    all_reasoning: list[str] = []
    trace_entries: list[dict] = []

    structured_llm = get_structured_llm(Tier2Output)

    async with async_session() as session:
        store = DocumentStore(session)

        for doc_id in selected_doc_ids:
            doc = await store.get_document(doc_id)

            # Lazy ingestion: only extract docs that tier1 selected
            if not doc:
                logger.info("Lazy-indexing selected document %s", doc_id)
                try:
                    await download_and_extract_document.ainvoke({"doc_id": int(doc_id)})
                    doc = await store.get_document(doc_id)
                except Exception:
                    logger.error("Failed to index document %s, skipping", doc_id)
                    continue

            if not doc:
                logger.warning("Document %s not found after indexing, skipping", doc_id)
                continue

            sections = await store.get_sections_for_doc(doc_id)

            # If no sections exist, build them from page content
            if not sections:
                logger.info("Building sections for document %s", doc_id)
                pages = await store.get_pages_for_doc(doc_id)
                page_texts = [p.text_content or "" for p in pages]
                section_infos = await build_sections(page_texts)
                sections = await store.upsert_sections(
                    doc_id, [s.model_dump() for s in section_infos]
                )

            # Build section summary text for LLM
            section_lines = []
            for sec in sections:
                section_lines.append(
                    f"- ID: {sec.id} | Label: {sec.label} "
                    f"| Pages: {sec.page_start + 1}–{sec.page_end + 1}\n"
                    f"  Summary: {sec.summary}"
                )

            section_summaries = "\n".join(section_lines)

            user_msg = TIER2_USER.format(
                query=state["query"],
                doc_title=doc.title,
                doc_id=doc_id,
                section_summaries=section_summaries,
            )

            try:
                result: Tier2Output = await structured_llm.ainvoke([
                    SystemMessage(content=TIER2_SYSTEM),
                    HumanMessage(content=user_msg),
                ])
            except Exception:
                logger.error("Tier2 structured LLM call failed for doc %s, skipping", doc_id)
                trace_entries.append({
                    "tier": 2, "doc_id": doc_id, "doc_title": doc.title,
                    "error": "structured_output_failed",
                })
                continue

            # Sort by priority, collect IDs
            sorted_sections = sorted(result.selected_sections, key=lambda s: s.priority)
            selected_ids = [s.section_id for s in sorted_sections]
            all_selected_section_ids.extend(selected_ids)
            all_reasoning.append(f"[{doc.title}] {result.reasoning}")

            trace_entries.append({
                "tier": 2,
                "doc_id": doc_id,
                "doc_title": doc.title,
                "reasoning": result.reasoning,
                "selected": [s.model_dump() for s in sorted_sections],
                "skipped": result.skipped_sections,
                "skip_reason": result.skip_reason,
            })

    return {
        "selected_section_ids": all_selected_section_ids,
        "tier2_reasoning": " | ".join(all_reasoning),
        "reasoning_trace": trace_entries,
    }
