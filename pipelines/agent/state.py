"""LangGraph RetrievalState for the 3-tier RAG pipeline."""

import operator
from typing import Annotated, TypedDict

from langchain_core.messages import BaseMessage


class RetrievalState(TypedDict):
    # Input
    query: str
    chat_history: list[dict]  # [{role, content}, ...] from Open WebUI conversation
    query_type: str  # "document_query" | "follow_up" | "general_chat"

    # Search phase (tool-calling ReAct loop)
    messages: Annotated[list[BaseMessage], operator.add]
    paperless_hits: Annotated[list[dict], operator.add]

    # Tier 1
    selected_doc_ids: list[str]
    tier1_reasoning: str

    # Tier 2
    selected_section_ids: list[str]
    tier2_reasoning: str

    # Tier 3
    final_answer: str

    # Fallback tracking
    _did_paperless_fallback: bool

    # Observability
    reasoning_trace: Annotated[list[dict], operator.add]
