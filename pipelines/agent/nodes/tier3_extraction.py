"""Tier 3 page-level extraction + answer node.

Loads page content for selected sections and generates the final answer.
Uses a map-reduce strategy when content exceeds the LLM's effective context budget.
"""

import logging
import os

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from agent.llm import get_effective_context, get_llm
from agent.prompts.tier3 import TIER3_MAP_PROMPT, TIER3_SYSTEM, TIER3_USER
from agent.state import RetrievalState
from store.db import async_session
from store.document_store import DocumentStore

logger = logging.getLogger(__name__)

MAX_PAGES_PER_SECTION = int(os.getenv("TIER3_MAX_PAGES_PER_SECTION", "20"))
MAX_PAGES_TOTAL = int(os.getenv("TIER3_MAX_PAGES_TOTAL", "40"))

# Approximate chars-per-token for Ollama models (English text)
CHARS_PER_TOKEN = 3.5


def _estimate_tokens(text: str) -> int:
    """Rough token estimate from character count."""
    return int(len(text) / CHARS_PER_TOKEN)


async def tier3_extraction(state: RetrievalState) -> dict:
    """Load full page content for selected sections and generate the final answer."""

    selected_section_ids = state.get("selected_section_ids", [])

    async with async_session() as session:
        store = DocumentStore(session)

        # Collect page content from all selected sections (with limits)
        content_blocks: list[str] = []
        page_nums_loaded: list[int] = []
        truncated = False

        for section_id in selected_section_ids:
            if len(content_blocks) >= MAX_PAGES_TOTAL:
                truncated = True
                break

            pages = await store.get_pages_for_section(section_id)
            section_loaded = 0

            for page in pages:
                if len(content_blocks) >= MAX_PAGES_TOTAL:
                    truncated = True
                    break
                if section_loaded >= MAX_PAGES_PER_SECTION:
                    truncated = True
                    break

                block_parts = [f"--- Page {page.page_num + 1} (doc: {page.doc_id}) ---"]

                if page.text_content:
                    block_parts.append(page.text_content)

                if page.image_descriptions:
                    for i, desc in enumerate(page.image_descriptions):
                        if desc:
                            block_parts.append(f"[Figure {i + 1}: {desc}]")

                content_blocks.append("\n".join(block_parts))
                page_nums_loaded.append(page.page_num + 1)
                section_loaded += 1

    if truncated:
        logger.warning(
            "Tier3 truncated: loaded %d pages (max %d total, %d per section)",
            len(content_blocks), MAX_PAGES_TOTAL, MAX_PAGES_PER_SECTION,
        )

    if not content_blocks:
        return {
            "final_answer": "I could not find relevant content in the selected document sections to answer your question.",
            "reasoning_trace": [{"tier": 3, "status": "no_content"}],
        }

    page_content = "\n\n".join(content_blocks)

    # ── Check if content fits within context budget ──────────────
    effective_ctx = get_effective_context()
    content_budget = int(effective_ctx * 0.7)  # Reserve 30% for system + query + output
    estimated_tokens = _estimate_tokens(page_content)
    use_map_reduce = estimated_tokens > content_budget

    llm = get_llm()

    if use_map_reduce:
        logger.info(
            "Tier3 map-reduce: ~%d tokens exceeds budget %d, mapping %d pages",
            estimated_tokens, content_budget, len(content_blocks),
        )

        # ── Map pass: focused extraction per page ────────────────
        extractions: list[str] = []
        for block in content_blocks:
            map_msg = TIER3_MAP_PROMPT.format(query=state["query"], page_text=block)
            try:
                map_response = await llm.ainvoke([HumanMessage(content=map_msg)])
                text = map_response.content.strip()
                if text and "no relevant information" not in text.lower():
                    extractions.append(text)
            except Exception:
                logger.warning("Map pass failed for a page block, skipping")

        if not extractions:
            return {
                "final_answer": "I reviewed the selected pages but found no information relevant to your query.",
                "reasoning_trace": [{
                    "tier": 3,
                    "pages_loaded": len(content_blocks),
                    "page_numbers": page_nums_loaded,
                    "truncated": truncated,
                    "strategy": "map_reduce",
                    "extractions_with_content": 0,
                }],
            }

        # Replace page_content with compressed extractions for the reduce pass
        page_content = "\n\n".join(extractions)
        logger.info(
            "Tier3 map complete: %d/%d pages had relevant content, ~%d tokens (was ~%d)",
            len(extractions), len(content_blocks),
            _estimate_tokens(page_content), estimated_tokens,
        )

    # ── Reduce pass (or single pass if content fit) ──────────────
    user_msg = TIER3_USER.format(
        query=state["query"],
        page_content=page_content,
    )

    # Build messages with optional conversation history for follow-up context
    llm_messages = [SystemMessage(content=TIER3_SYSTEM)]
    chat_history = state.get("chat_history", [])
    if chat_history:
        for entry in chat_history[-6:]:  # Last 3 exchanges
            role = entry.get("role", "user")
            content = entry.get("content", "")
            if role == "user":
                llm_messages.append(HumanMessage(content=content))
            elif role == "assistant":
                llm_messages.append(AIMessage(content=content))
    llm_messages.append(HumanMessage(content=user_msg))

    response = await llm.ainvoke(llm_messages)

    answer = response.content

    # ── Build trace ──────────────────────────────────────────────
    trace: dict = {
        "tier": 3,
        "pages_loaded": len(content_blocks),
        "page_numbers": page_nums_loaded,
        "truncated": truncated,
        "answer_length": len(answer),
        "strategy": "map_reduce" if use_map_reduce else "single_pass",
    }
    if use_map_reduce:
        trace["map_pages"] = len(content_blocks)
        trace["extractions_with_content"] = len(extractions)
        trace["estimated_tokens_before"] = estimated_tokens
        trace["estimated_tokens_after"] = _estimate_tokens(page_content)

    return {
        "final_answer": answer,
        "reasoning_trace": [trace],
    }
