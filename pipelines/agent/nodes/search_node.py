"""Agent node — invokes LLM with tools bound."""

import logging

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_ollama import ChatOllama

from agent.llm import get_llm
from agent.prompts.decomposition import AGENT_SYSTEM_PROMPT
from agent.state import AgentState
from agent.tools.paperless_tools import (
    preview_document,
    search_database,
    search_paperless,
)

logger = logging.getLogger(__name__)

MAX_ITERATIONS = 8

TOOLS = [search_database, search_paperless, preview_document]


def get_agent_llm() -> ChatOllama:
    """Create the LLM with tools bound and thinking enabled."""
    return get_llm(thinking=True).bind_tools(TOOLS)


def _count_current_turn_tool_calls(messages: list) -> int:
    """Count tool calls in the current turn only (since the last HumanMessage)."""
    count = 0
    for m in reversed(messages):
        if isinstance(m, HumanMessage):
            break
        if isinstance(m, AIMessage) and m.tool_calls:
            count += 1
    return count


async def agent_node(state: AgentState) -> dict:
    """Invoke the LLM. If it returns tool calls, the graph routes to tool_node.
    If it returns text, the graph routes to END."""
    messages = state.get("messages", [])

    if _count_current_turn_tool_calls(messages) >= MAX_ITERATIONS:
        logger.warning("Agent hit max iterations (%d), forcing stop", MAX_ITERATIONS)
        return {
            "messages": [
                AIMessage(
                    content="I was unable to complete the search. Please try rephrasing your question."
                )
            ],
        }

    llm = get_agent_llm()
    response = await llm.ainvoke(messages)

    return {"messages": [response]}
