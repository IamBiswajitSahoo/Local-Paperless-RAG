"""LangGraph assembly — simple ReAct loop with 3 tools."""

import logging

from langgraph.graph import END, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

from agent.nodes.search_node import TOOLS, agent_node
from agent.state import AgentState

logger = logging.getLogger(__name__)


def build_graph() -> StateGraph:
    """Assemble the 2-node ReAct graph.

    Graph topology:
        [entry] → agent_node ←→ tool_node
                       ↓
                      END (when LLM responds without tool calls)
    """
    tool_node = ToolNode(TOOLS)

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
    """Build and compile the graph.

    Args:
        checkpointer: Required for cross-turn context persistence.
                      Use MemorySaver() for testing, PostgresSaver for production.
    """
    graph = build_graph()
    return graph.compile(checkpointer=checkpointer)
