"""LangGraph graph assembly — 3-tier hierarchical RAG pipeline."""

import logging

from langchain_core.messages import AIMessage
from langgraph.graph import END, StateGraph
from langgraph.prebuilt import ToolNode

from agent.nodes.search_node import search_agent
from agent.nodes.tier1_routing import tier1_routing
from agent.nodes.tier2_navigation import tier2_navigation
from agent.nodes.tier3_extraction import tier3_extraction
from agent.state import RetrievalState
from agent.tools.paperless_tools import download_and_extract_document, search_paperless

logger = logging.getLogger(__name__)


def _extract_paperless_hits(state: RetrievalState) -> dict:
    """Post-search node: extract paperless hit data from tool call results in messages."""
    hits = []
    for msg in state.get("messages", []):
        # ToolMessages from search_paperless contain the hit list
        if hasattr(msg, "name") and msg.name == "search_paperless":
            import json
            try:
                content = msg.content
                if isinstance(content, str):
                    parsed = json.loads(content)
                    if isinstance(parsed, list):
                        hits.extend(parsed)
                elif isinstance(content, list):
                    hits.extend(content)
            except (json.JSONDecodeError, TypeError):
                pass
    return {"paperless_hits": hits}


def _should_continue_search(state: RetrievalState) -> str:
    """Route after search_agent: if LLM wants to call tools, go to tools; otherwise proceed."""
    messages = state.get("messages", [])
    if not messages:
        return "tier1_routing"

    last_message = messages[-1]

    # If the last message has tool calls, route to tool execution
    if isinstance(last_message, AIMessage) and last_message.tool_calls:
        return "tools"

    # Otherwise, search is done — extract hits and move to tier 1
    return "extract_hits"


def build_graph() -> StateGraph:
    """Assemble the full LangGraph pipeline.

    Graph topology:
        [entry] → search_agent ←──────────────┐
                      │                        │
                 _should_continue_search   (ReAct loop)
                      │                        │
               ┌──────┴──────────┐             │
               ▼                 ▼             │
          "tools"          "extract_hits"       │
               │                 │             │
          [ToolNode] ────────────┘             │
                                 │
                          tier1_routing
                                 │
                          tier2_navigation
                                 │
                          tier3_extraction
                                 │
                                END
    """
    tools = [search_paperless, download_and_extract_document]
    tool_node = ToolNode(tools)

    graph = StateGraph(RetrievalState)

    # Add nodes
    graph.add_node("search_agent", search_agent)
    graph.add_node("tools", tool_node)
    graph.add_node("extract_hits", _extract_paperless_hits)
    graph.add_node("tier1_routing", tier1_routing)
    graph.add_node("tier2_navigation", tier2_navigation)
    graph.add_node("tier3_extraction", tier3_extraction)

    # Set entry point
    graph.set_entry_point("search_agent")

    # Search agent routing
    graph.add_conditional_edges(
        "search_agent",
        _should_continue_search,
        {
            "tools": "tools",
            "extract_hits": "extract_hits",
        },
    )

    # Tool execution loops back to search agent (ReAct)
    graph.add_edge("tools", "search_agent")

    # After extracting hits, proceed through the tiers
    graph.add_edge("extract_hits", "tier1_routing")
    graph.add_edge("tier1_routing", "tier2_navigation")
    graph.add_edge("tier2_navigation", "tier3_extraction")
    graph.add_edge("tier3_extraction", END)

    return graph


def compile_graph():
    """Build and compile the graph, ready for invocation."""
    graph = build_graph()
    return graph.compile()
