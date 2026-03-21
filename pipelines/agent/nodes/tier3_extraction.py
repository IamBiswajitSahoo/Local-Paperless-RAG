"""Tier 3 page-level extraction + answer node — reads full page content and generates answer."""

import logging
import os

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_ollama import ChatOllama

from agent.prompts.tier3 import TIER3_SYSTEM, TIER3_USER
from agent.state import RetrievalState
from store.db import async_session
from store.document_store import DocumentStore

logger = logging.getLogger(__name__)

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
LLM_MODEL = os.getenv("LLM_MODEL", "gpt-oss:20b")


async def tier3_extraction(state: RetrievalState) -> dict:
    """Load full page content for selected sections and generate the final answer."""

    selected_section_ids = state.get("selected_section_ids", [])

    async with async_session() as session:
        store = DocumentStore(session)

        # Collect page content from all selected sections
        content_blocks: list[str] = []
        for section_id in selected_section_ids:
            pages = await store.get_pages_for_section(section_id)
            for page in pages:
                block_parts = [f"--- Page {page.page_num + 1} (doc: {page.doc_id}) ---"]

                if page.text_content:
                    block_parts.append(page.text_content)

                if page.image_descriptions:
                    for i, desc in enumerate(page.image_descriptions):
                        if desc:
                            block_parts.append(f"[Figure {i + 1}: {desc}]")

                content_blocks.append("\n".join(block_parts))

    if not content_blocks:
        return {
            "final_answer": "I could not find relevant content in the selected document sections to answer your question.",
            "reasoning_trace": [{"tier": 3, "status": "no_content"}],
        }

    page_content = "\n\n".join(content_blocks)

    # Generate final answer
    llm = ChatOllama(base_url=OLLAMA_URL, model=LLM_MODEL, temperature=0)

    user_msg = TIER3_USER.format(
        query=state["query"],
        page_content=page_content,
    )

    response = await llm.ainvoke([
        SystemMessage(content=TIER3_SYSTEM),
        HumanMessage(content=user_msg),
    ])

    answer = response.content

    return {
        "final_answer": answer,
        "reasoning_trace": [{
            "tier": 3,
            "pages_loaded": len(content_blocks),
            "answer_length": len(answer),
        }],
    }
