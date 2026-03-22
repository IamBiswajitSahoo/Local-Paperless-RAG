"""LangGraph graph assembly — 3-tier hierarchical RAG pipeline."""

import json
import logging

from langchain_core.messages import AIMessage
from langgraph.graph import END, StateGraph
from langgraph.prebuilt import ToolNode
from langgraph.types import interrupt

from agent.nodes.classify_query import classify_query
from agent.nodes.general_chat import general_chat
from agent.nodes.search_node import search_agent
from agent.nodes.tier1_routing import tier1_routing
from agent.nodes.tier2_navigation import tier2_navigation
from agent.nodes.tier3_extraction import tier3_extraction
from agent.state import RetrievalState
from agent.tools.paperless_tools import ask_user, download_and_extract_document, search_local_index, search_paperless

logger = logging.getLogger(__name__)

_FALLBACK_KEY = "_did_paperless_fallback"


def _parse_search_results(state: RetrievalState) -> dict:
    """Post-search node: parse document hits from tool call result messages."""
    hits = []
    seen_ids = set()

    for msg in state.get("messages", []):
        if not hasattr(msg, "name") or msg.name not in ("search_paperless", "search_local_index"):
            continue
        try:
            content = msg.content
            if isinstance(content, str):
                parsed = json.loads(content)
                if isinstance(parsed, list):
                    for item in parsed:
                        doc_id = str(item.get("id", ""))
                        if doc_id and doc_id not in seen_ids:
                            seen_ids.add(doc_id)
                            hits.append(item)
        except (json.JSONDecodeError, TypeError):
            logger.debug("Failed to parse search result from message: %s", msg.name)

    return {"paperless_hits": hits}


def _has_successful_index(messages: list) -> bool:
    """Check if any tool message indicates a document was successfully indexed."""
    from langchain_core.messages import ToolMessage
    for msg in messages:
        if (isinstance(msg, ToolMessage)
                and msg.name == "download_and_extract_document"
                and "indexed" in (msg.content or "")):
            return True
    return False


def _route_after_search(state: RetrievalState) -> str:
    """Route after search_agent: tool calls → tools/ask_user, otherwise → parse_search_results."""
    messages = state.get("messages", [])
    if not messages:
        return "parse_search_results"

    last_message = messages[-1]

    if isinstance(last_message, AIMessage) and last_message.tool_calls:
        # If a document was already indexed, don't allow ask_user — force completion
        if _has_successful_index(messages):
            # Check if LLM is trying to call ask_user after a successful index — block it
            tool_names = {tc["name"] for tc in last_message.tool_calls}
            if tool_names == {"ask_user"}:
                logger.info("Blocking ask_user after successful index — forcing search completion")
                return "parse_search_results"

        for tc in last_message.tool_calls:
            if tc["name"] == "ask_user":
                return "ask_user"
        return "tools"

    return "parse_search_results"


async def _ask_user_handler(state: RetrievalState) -> dict:
    """Handle ask_user tool calls by interrupting for user input."""
    from langchain_core.messages import ToolMessage

    messages = state.get("messages", [])
    last_message = messages[-1]

    # Extract the ask_user tool call arguments
    tool_call = None
    for tc in last_message.tool_calls:
        if tc["name"] == "ask_user":
            tool_call = tc
            break

    if not tool_call:
        return {}

    args = tool_call.get("args", {})

    # Interrupt with structured data for the test script to display
    user_response = interrupt({
        "type": "clarification",
        "question": args.get("question", "I need more information to find the right document."),
        "prefilled": {
            "document_name": args.get("document_name"),
            "document_type": args.get("document_type"),
            "tags": args.get("tags"),
            "correspondent": args.get("correspondent"),
        },
    })

    # user_response is a dict with confirmed/corrected fields
    response_text = []
    if isinstance(user_response, dict):
        for key, val in user_response.items():
            if val:
                response_text.append(f"{key}: {val}")
        response_str = "; ".join(response_text) if response_text else "No additional info provided."
    else:
        response_str = str(user_response)

    return {
        "messages": [
            ToolMessage(content=response_str, tool_call_id=tool_call["id"]),
        ],
    }


async def _select_document(state: RetrievalState) -> dict:
    """If multiple candidates exist and none are indexed yet, ask the user to pick one."""
    hits = state.get("paperless_hits", [])

    # Filter to only un-indexed hits (indexed ones are already handled)
    from store.db import async_session
    from store.document_store import DocumentStore

    async with async_session() as session:
        store = DocumentStore(session)
        unindexed = []
        indexed = []
        for hit in hits:
            doc_id = str(hit.get("id", ""))
            if await store.document_exists(doc_id):
                indexed.append(hit)
            else:
                unindexed.append(hit)

    # If we already have indexed docs or only 0-1 unindexed candidates, skip selection
    if indexed or len(unindexed) <= 1:
        return {}

    # Multiple unindexed candidates — ask the user to choose
    candidates = []
    for i, hit in enumerate(unindexed[:5]):  # Show max 5 options
        tags = hit.get("tags", [])
        tag_str = ", ".join(str(t) for t in tags[:4]) if tags else "—"
        candidates.append({
            "option": i + 1,
            "id": hit.get("id"),
            "title": hit.get("title", "Unknown"),
            "type": hit.get("document_type", "?"),
            "correspondent": hit.get("correspondent", "?"),
            "tags": tag_str,
            "page_count": hit.get("page_count", "?"),
            "created": hit.get("created", "?"),
        })

    # Interrupt the graph — caller must resume with the user's choice
    user_choice = interrupt({
        "type": "document_selection",
        "message": "Multiple documents found. Which one should I look at?",
        "candidates": candidates,
    })

    # user_choice is the option number (1-based) returned when the graph resumes
    try:
        selected_idx = int(user_choice) - 1
    except (ValueError, TypeError):
        logger.warning("Invalid user choice %r, defaulting to first option", user_choice)
        selected_idx = 0

    if 0 <= selected_idx < len(unindexed):
        selected_hit = unindexed[selected_idx]
        doc_id = selected_hit.get("id")
        if doc_id:
            doc_id_str = str(doc_id)
            logger.info("User selected document %s, indexing...", doc_id)
            await download_and_extract_document.ainvoke({"doc_id": doc_id})
            return {"selected_doc_ids": [doc_id_str]}

    return {}


def _after_tier1(state: RetrievalState) -> str:
    """Route after tier1: if no docs selected and we haven't tried paperless yet, fallback."""
    selected = state.get("selected_doc_ids", [])
    did_fallback = state.get(_FALLBACK_KEY, False)

    if not selected and not did_fallback:
        logger.info("Tier1 selected no documents — falling back to paperless search")
        return "paperless_fallback"

    return "tier2_navigation"


async def _paperless_fallback(state: RetrievalState) -> dict:
    """Fallback: search paperless-ngx directly when local index had no relevant docs."""
    query = state["query"]

    result = await search_paperless.ainvoke({"query": query})

    hits = []
    if isinstance(result, str):
        try:
            parsed = json.loads(result)
            if isinstance(parsed, list):
                hits = parsed
        except (json.JSONDecodeError, TypeError):
            logger.debug("Failed to parse paperless fallback result")
    elif isinstance(result, list):
        hits = result

    # Index the top hit if found
    if hits:
        top_hit = hits[0]
        doc_id = top_hit.get("id")
        if doc_id:
            try:
                await download_and_extract_document.ainvoke({"doc_id": doc_id})
            except Exception:
                logger.error("Failed to index document %s during fallback", doc_id)

    return {
        "paperless_hits": hits,
        _FALLBACK_KEY: True,
    }


def _route_after_classify(state: RetrievalState) -> str:
    """Route based on query classification: general_chat, follow_up, or document_query."""
    query_type = state.get("query_type", "document_query")
    if query_type == "general_chat":
        return "general_chat"
    if query_type == "follow_up" and state.get("selected_doc_ids"):
        return "follow_up_shortcut"
    return "search_agent"


async def _follow_up_shortcut(state: RetrievalState) -> dict:
    """For follow-up queries, reuse existing document selections from checkpointed state."""
    logger.info("Follow-up query — reusing %d selected docs", len(state.get("selected_doc_ids", [])))
    return {}


def build_graph() -> StateGraph:
    """Assemble the full LangGraph pipeline.

    Graph topology:
        [entry] → classify_query
                      │
            ┌─────────┼──────────────┐
            ▼         ▼              ▼
      general_chat  search_agent   follow_up_shortcut
            │         │              │
           END    (ReAct loop)    tier2_navigation
                      │              │
                 _route_after_search  tier3_extraction
                      │              │
               ┌──────┴──────┐      END
               ▼             ▼
          "tools"  "parse_search_results"
               │             │
          [ToolNode]─────────┘
                             │
                      select_document  ← (interrupt if multiple)
                             │
                      tier1_routing
                             │
                 ┌───────────┴───────────┐
                 ▼                       ▼
          tier2_navigation      paperless_fallback
                 │                       │
          tier3_extraction        tier1_routing (retry)
                 │
                END
    """
    tools = [search_local_index, search_paperless, download_and_extract_document]
    tool_node = ToolNode(tools)

    graph = StateGraph(RetrievalState)

    # Add nodes
    graph.add_node("classify_query", classify_query)
    graph.add_node("general_chat", general_chat)
    graph.add_node("follow_up_shortcut", _follow_up_shortcut)
    graph.add_node("search_agent", search_agent)
    graph.add_node("tools", tool_node)
    graph.add_node("ask_user", _ask_user_handler)
    graph.add_node("parse_search_results", _parse_search_results)
    graph.add_node("select_document", _select_document)
    graph.add_node("tier1_routing", tier1_routing)
    graph.add_node("paperless_fallback", _paperless_fallback)
    graph.add_node("tier2_navigation", tier2_navigation)
    graph.add_node("tier3_extraction", tier3_extraction)

    # Entry point: classify the query first
    graph.set_entry_point("classify_query")

    # Classification routing
    graph.add_conditional_edges(
        "classify_query",
        _route_after_classify,
        {
            "general_chat": "general_chat",
            "follow_up_shortcut": "follow_up_shortcut",
            "search_agent": "search_agent",
        },
    )

    # General chat → END
    graph.add_edge("general_chat", END)

    # Follow-up shortcut → tier2 (reuses existing doc selections)
    graph.add_edge("follow_up_shortcut", "tier2_navigation")

    # Search agent routing (ReAct loop)
    graph.add_conditional_edges(
        "search_agent",
        _route_after_search,
        {
            "tools": "tools",
            "ask_user": "ask_user",
            "parse_search_results": "parse_search_results",
        },
    )

    # Tool execution loops back to search agent (ReAct)
    graph.add_edge("tools", "search_agent")

    # After user clarification, loop back to search agent with new info
    graph.add_edge("ask_user", "search_agent")

    # After parsing search results, ask user to select if needed
    graph.add_edge("parse_search_results", "select_document")

    # After selection, proceed to tier1
    graph.add_edge("select_document", "tier1_routing")

    # After tier1: either continue or fallback
    graph.add_conditional_edges(
        "tier1_routing",
        _after_tier1,
        {
            "tier2_navigation": "tier2_navigation",
            "paperless_fallback": "paperless_fallback",
        },
    )

    # Paperless fallback loops back to tier1
    graph.add_edge("paperless_fallback", "tier1_routing")

    # Normal flow
    graph.add_edge("tier2_navigation", "tier3_extraction")
    graph.add_edge("tier3_extraction", END)

    return graph


def compile_graph(checkpointer=None):
    """Build and compile the graph, ready for invocation.

    Args:
        checkpointer: Required for interrupt/resume (human-in-the-loop).
                      Use MemorySaver() for testing, PostgresSaver for production.
    """
    graph = build_graph()
    return graph.compile(checkpointer=checkpointer)
