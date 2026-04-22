"""LangGraph assembly — tool-driven routing with focused subgraphs.

Graph topology:
    [entry] → main_agent ←→ main_tools (ReAct loop)
                                ↓ (route_to set by routing tool)
                           ingest_subgraph / web_subgraph
                                ↓
                           clear_route → main_agent (resume)
                                ↓ (no tool calls + route_to empty)
                               END
"""

import logging
import os
from datetime import datetime
from zoneinfo import ZoneInfo

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.graph import END, StateGraph
from langgraph.prebuilt import ToolNode, create_react_agent

from agent.llm import get_llm
from agent.prompts.ingest import INGEST_SYSTEM_PROMPT
from agent.prompts.main import MAIN_SYSTEM_PROMPT
from agent.prompts.web import WEB_SYSTEM_PROMPT
from agent.state import AgentState
from agent.tools import ALL_TOOLS, INGEST_TOOLS, MAIN_DEFERRED, MAIN_TOOLS, WEB_TOOLS
from agent.tools.utilities import register_callable_tools, register_tools_for_search

logger = logging.getLogger(__name__)

register_tools_for_search(ALL_TOOLS)
register_callable_tools(MAIN_DEFERRED)

MAIN_MAX_ITERATIONS = 10

_ROUTING_TOOLS = {"RequestIngest": "ingest", "RequestWebSearch": "web"}
_MAIN_TOOL_NAMES = {t.name for t in MAIN_TOOLS}

_main_tool_node = ToolNode(MAIN_TOOLS, handle_tool_errors=True)


# ── Node functions ────────────────────────────────────────────


def _count_main_agent_tool_calls(messages: list) -> int:
    """Count only main-agent tool calls since the last HumanMessage.

    Ignores tool calls from ingest/web subgraphs so the iteration
    limit applies only to the main agent's own ReAct cycles.
    """
    count = 0
    for m in reversed(messages):
        if isinstance(m, HumanMessage):
            break
        if isinstance(m, AIMessage) and m.tool_calls:
            if any(tc["name"] in _MAIN_TOOL_NAMES for tc in m.tool_calls):
                count += len(m.tool_calls)
    return count


async def main_agent_node(state: AgentState) -> dict:
    """Invoke the main LLM with vault-search tools bound."""
    messages = state["messages"]

    if _count_main_agent_tool_calls(messages) >= MAIN_MAX_ITERATIONS:
        logger.warning("Main agent hit max iterations (%d)", MAIN_MAX_ITERATIONS)
        return {
            "messages": [
                AIMessage(
                    content="I was unable to complete the request. "
                    "Please try rephrasing your question."
                )
            ],
        }

    tz = ZoneInfo(os.getenv("TZ", "Asia/Kolkata"))
    now = datetime.now(tz)
    time_ctx = (
        f"\n\nCURRENT DATE/TIME: {now.strftime('%A, %d %B %Y, %I:%M %p')} "
        f"({now.strftime('%Z')})"
    )

    llm_messages = [SystemMessage(content=MAIN_SYSTEM_PROMPT + time_ctx)] + messages
    llm = get_llm(thinking=True).bind_tools(MAIN_TOOLS)
    response = await llm.ainvoke(llm_messages)
    return {"messages": [response]}


async def main_tools_with_routing(state: AgentState) -> dict:
    """Run tools and detect routing signals from RequestIngest/RequestWebSearch."""
    result = await _main_tool_node.ainvoke(state)
    for msg in result.get("messages", []):
        route = _ROUTING_TOOLS.get(getattr(msg, "name", None))
        if route:
            result["route_to"] = route
            break
    return result


def clear_route(state: AgentState) -> dict:
    """Reset route_to after subgraph completes."""
    return {"route_to": ""}


# ── Conditional edges ─────────────────────────────────────────


def after_main_agent(state: AgentState) -> str:
    """Route after main agent: has tool calls → main_tools, else → END."""
    last_msg = state["messages"][-1]
    if isinstance(last_msg, AIMessage) and last_msg.tool_calls:
        return "main_tools"
    return END


def after_main_tools(state: AgentState) -> str:
    """Route after tools: routing signal set → subgraph, else → back to LLM."""
    route = state.get("route_to", "")
    if route == "ingest":
        return "ingest_subgraph"
    if route == "web":
        return "web_subgraph"
    return "main_agent"


# ── Graph assembly ────────────────────────────────────────────


def build_graph() -> StateGraph:
    """Assemble the routing graph with main agent + ingest/web subgraphs."""
    model = get_llm(thinking=True)

    ingest_subgraph = create_react_agent(
        model=model,
        tools=INGEST_TOOLS,
        name="ingest_agent",
        prompt=INGEST_SYSTEM_PROMPT,
    )

    web_subgraph = create_react_agent(
        model=model,
        tools=WEB_TOOLS,
        name="web_agent",
        prompt=WEB_SYSTEM_PROMPT,
    )

    graph = StateGraph(AgentState)
    graph.add_node("main_agent", main_agent_node)
    graph.add_node("main_tools", main_tools_with_routing)
    graph.add_node("ingest_subgraph", ingest_subgraph)
    graph.add_node("web_subgraph", web_subgraph)
    graph.add_node("clear_route", clear_route)

    graph.set_entry_point("main_agent")
    graph.add_conditional_edges("main_agent", after_main_agent)
    graph.add_conditional_edges("main_tools", after_main_tools)
    graph.add_edge("ingest_subgraph", "clear_route")
    graph.add_edge("web_subgraph", "clear_route")
    graph.add_edge("clear_route", "main_agent")

    return graph


def compile_graph(checkpointer=None):
    """Build and compile the graph."""
    graph = build_graph()
    return graph.compile(checkpointer=checkpointer)
