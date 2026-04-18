"""Agent node — invokes LLM with eager tools bound, deferred tools via CallTool."""

import logging

from langchain_core.messages import AIMessage, HumanMessage
from langchain_ollama import ChatOllama

from agent.llm import get_llm
from agent.prompts.decomposition import AGENT_SYSTEM_PROMPT
from agent.state import AgentState
from agent.tools import ALL_TOOLS, DEFERRED_TOOLS, EAGER_TOOLS
from agent.tools.utilities import register_callable_tools, register_tools_for_search

logger = logging.getLogger(__name__)

MAX_ITERATIONS = 12

TOOLS = EAGER_TOOLS

register_tools_for_search(ALL_TOOLS)
register_callable_tools(DEFERRED_TOOLS)


def get_agent_llm() -> ChatOllama:
    """Create the LLM with eager tools bound and thinking enabled."""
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
                    content="I was unable to complete the request. Please try rephrasing your question."
                )
            ],
        }

    llm = get_agent_llm()
    response = await llm.ainvoke(messages)

    return {"messages": [response]}
