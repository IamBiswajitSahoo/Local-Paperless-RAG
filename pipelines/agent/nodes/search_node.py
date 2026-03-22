"""Search agent node — ReAct loop with paperless search + extraction tools."""

import logging

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_ollama import ChatOllama

from agent.llm import get_llm
from agent.prompts.decomposition import SEARCH_AGENT_SYSTEM
from agent.state import RetrievalState
from agent.tools.paperless_tools import ask_user, download_and_extract_document, search_local_index, search_paperless

logger = logging.getLogger(__name__)

MAX_SEARCH_ITERATIONS = 8


def get_search_llm() -> ChatOllama:
    """Create the LLM with search tools bound."""
    return get_llm().bind_tools([search_local_index, search_paperless, download_and_extract_document, ask_user])


def _count_tool_calls(messages: list) -> int:
    """Count how many tool calls have been made in the conversation."""
    return sum(1 for m in messages if isinstance(m, AIMessage) and m.tool_calls)


async def search_agent(state: RetrievalState) -> dict:
    """ReAct search agent node — searches paperless and populates hits."""
    messages = state.get("messages", [])

    # Force stop if we've done too many iterations
    if _count_tool_calls(messages) >= MAX_SEARCH_ITERATIONS:
        logger.warning("Search agent hit max iterations (%d), forcing stop", MAX_SEARCH_ITERATIONS)
        return {
            "messages": [AIMessage(content="Search complete. Proceeding with the documents found so far.")],
        }

    llm = get_search_llm()

    if not messages:
        messages = [
            SystemMessage(content=SEARCH_AGENT_SYSTEM),
            HumanMessage(content=f"Find documents relevant to: {state['query']}"),
        ]

    response = await llm.ainvoke(messages)

    return {
        "messages": [response],
    }
