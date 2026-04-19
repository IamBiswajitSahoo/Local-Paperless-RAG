"""LangGraph assembly — ReAct loop with eager tools + CallTool proxy."""

import logging

from langgraph.graph import END, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

from agent.nodes.search_node import TOOLS, agent_node
from agent.state import AgentState

logger = logging.getLogger(__name__)


def build_graph() -> StateGraph:
    """Assemble the 2-node ReAct graph.

    The LLM only sees eager tools (8 tools including ToolSearch
    and CallTool). Deferred tools are invoked via the CallTool
    proxy, which dispatches internally.

    Graph topology:
        [entry] → agent_node ←→ tool_node
                       ↓
                      END (when LLM responds without tool calls)
    """
    tool_node = ToolNode(TOOLS, handle_tool_errors=True)

    graph = StateGraph(AgentState)
    graph.add_node("agent_node", agent_node)
    graph.add_node("tool_node", tool_node)

    graph.set_entry_point("agent_node")
    graph.add_conditional_edges("agent_node", tools_condition, {
        "tools": "tool_node",
        "__end__": END,
    })
    graph.add_edge("tool_node", "agent_node")

    return graph


def compile_graph(checkpointer=None):
    """Build and compile the graph."""
    graph = build_graph()
    return graph.compile(checkpointer=checkpointer)
