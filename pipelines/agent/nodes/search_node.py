"""Search agent node — ReAct loop with paperless search + extraction tools."""

import logging
import os

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_ollama import ChatOllama

from agent.prompts.decomposition import SEARCH_AGENT_SYSTEM
from agent.state import RetrievalState
from agent.tools.paperless_tools import download_and_extract_document, search_paperless

logger = logging.getLogger(__name__)

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
LLM_MODEL = os.getenv("LLM_MODEL", "gpt-oss:20b")


def get_search_llm() -> ChatOllama:
    """Create the LLM with search tools bound."""
    llm = ChatOllama(
        base_url=OLLAMA_URL,
        model=LLM_MODEL,
        temperature=0,
    )
    return llm.bind_tools([search_paperless, download_and_extract_document])


async def search_agent(state: RetrievalState) -> dict:
    """ReAct search agent node — searches paperless and populates hits."""
    llm = get_search_llm()

    messages = state.get("messages", [])
    if not messages:
        messages = [
            SystemMessage(content=SEARCH_AGENT_SYSTEM),
            HumanMessage(content=f"Find documents relevant to: {state['query']}"),
        ]

    response = await llm.ainvoke(messages)

    return {
        "messages": [response],
    }
