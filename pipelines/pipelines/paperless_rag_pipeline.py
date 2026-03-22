"""Open WebUI Pipeline — Paperless RAG Agent.

Connects the LangGraph 3-tier RAG pipeline to Open WebUI via an
OpenAI-compatible streaming API. Handles query classification,
conversation persistence, and interrupt-as-conversation flow.

Streams all LLM reasoning (search, routing, navigation, extraction)
to Open WebUI so users can see the agent's thinking process.
"""

import json
import logging
import os
from typing import AsyncGenerator

from langgraph.types import Command

logger = logging.getLogger(__name__)


class Pipeline:
    """Paperless RAG pipeline for Open WebUI."""

    def __init__(self):
        self.name = "Paperless RAG"
        self.graph = None
        self.checkpointer = None

    async def on_startup(self):
        """Initialize checkpointer and compile the graph."""
        from psycopg_pool import AsyncConnectionPool

        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

        from agent.graph import compile_graph
        from store.db import run_migrations

        # Run DB migrations
        await run_migrations()

        # Setup PostgresSaver — uses psycopg (not SQLAlchemy)
        dsn = os.getenv("POSTGRES_DSN", "")
        pg_dsn = dsn.replace("postgresql+asyncpg://", "postgresql://")

        pool = AsyncConnectionPool(conninfo=pg_dsn, open=False)
        await pool.open()
        self.checkpointer = AsyncPostgresSaver(pool)
        await self.checkpointer.setup()

        self.graph = compile_graph(checkpointer=self.checkpointer)
        logger.info("Paperless RAG pipeline started")

    async def on_shutdown(self):
        """Close checkpointer connections."""
        if self.checkpointer and hasattr(self.checkpointer, "conn"):
            await self.checkpointer.conn.close()
        logger.info("Paperless RAG pipeline stopped")

    async def pipe(self, body: dict) -> AsyncGenerator[str, None]:
        """Process a chat completion request and stream the response.

        Streams ALL LLM reasoning to the user:
        - Search agent thinking + tool calls
        - Tier 1/2 routing reasoning
        - Tier 3 final answer tokens
        - General chat response

        Status messages are shown as italicized headers when nodes start.

        Args:
            body: OpenAI-compatible request body with messages, chat_id, etc.

        Yields:
            SSE-formatted JSON chunks.
        """
        messages = body.get("messages", [])
        chat_id = body.get("chat_id")
        if not chat_id:
            raise ValueError("chat_id is required")

        config = {"configurable": {"thread_id": chat_id}}

        # Extract current query and chat history
        user_messages = [m for m in messages if m.get("role") == "user"]
        query = user_messages[-1]["content"] if user_messages else ""

        chat_history = []
        for m in messages[:-1]:
            role = m.get("role")
            if role in ("user", "assistant"):
                chat_history.append({"role": role, "content": m.get("content", "")})

        # Check for pending interrupt (resume flow)
        graph_input = await self._build_graph_input(query, chat_history, config)

        # Stream graph events — all LLM tokens visible to user
        current_node = None
        async for event in self.graph.astream_events(
            graph_input, config=config, version="v2"
        ):
            kind = event.get("event", "")
            name = event.get("name", "")

            # Track active node for status headers
            if kind == "on_chain_start" and name in _STATUS_NODES:
                current_node = name
                status = _STATUS_NODES[name]
                yield _sse_chunk(f"\n\n*{status}*\n\n")

            elif kind == "on_chain_end" and name == current_node:
                current_node = None

            # Stream ALL LLM tokens — search reasoning, routing, answer
            elif kind == "on_chat_model_stream":
                chunk = event.get("data", {}).get("chunk")
                if chunk and hasattr(chunk, "content") and chunk.content:
                    text = chunk.content
                    if isinstance(text, str) and text:
                        yield _sse_chunk(text)

            # Show tool calls (search results, download progress)
            elif kind == "on_tool_start":
                tool_name = name
                tool_input = event.get("data", {}).get("input", {})
                if isinstance(tool_input, dict):
                    args_str = ", ".join(f"{k}={v!r}" for k, v in tool_input.items())
                else:
                    args_str = str(tool_input)
                yield _sse_chunk(f"\n`{tool_name}({args_str})`\n")

            elif kind == "on_tool_end":
                yield _sse_chunk("\n")

        # Check for interrupt after streaming completes
        state = await self.graph.aget_state(config)
        if state.tasks and any(
            hasattr(t, "interrupts") and t.interrupts for t in state.tasks
        ):
            question = self._format_interrupt_as_message(state)
            yield _sse_chunk(f"\n\n{question}")

        yield "data: [DONE]\n\n"

    async def _build_graph_input(
        self, query: str, chat_history: list[dict], config: dict
    ) -> dict | Command:
        """Check for pending interrupts and build the appropriate graph input."""
        try:
            state = await self.graph.aget_state(config)
            if state.tasks and any(
                hasattr(t, "interrupts") and t.interrupts for t in state.tasks
            ):
                # This message is a response to a pending interrupt
                return Command(resume=self._parse_interrupt_response(query, state))
        except Exception:
            pass  # No prior state — fresh invocation

        return {
            "query": query,
            "chat_history": chat_history,
        }

    def _parse_interrupt_response(self, query: str, state) -> str | dict:
        """Parse user's message as a response to a pending interrupt."""
        for task in state.tasks:
            if not hasattr(task, "interrupts") or not task.interrupts:
                continue
            for intr in task.interrupts:
                interrupt_data = intr.value
                if isinstance(interrupt_data, dict):
                    if interrupt_data.get("type") == "document_selection":
                        return query.strip()
                    elif interrupt_data.get("type") == "clarification":
                        return {"document_name": query.strip()}
        return query

    def _format_interrupt_as_message(self, state) -> str:
        """Convert interrupt data into a readable assistant message."""
        for task in state.tasks:
            if not hasattr(task, "interrupts") or not task.interrupts:
                continue
            for intr in task.interrupts:
                data = intr.value
                if not isinstance(data, dict):
                    continue

                if data.get("type") == "document_selection":
                    lines = [data.get("message", "Multiple documents found. Which one?"), ""]
                    for c in data.get("candidates", []):
                        lines.append(
                            f"**{c['option']}.** {c['title']} "
                            f"({c.get('type', '?')}, {c.get('correspondent', '?')})"
                        )
                    lines.append("\nReply with the number of your choice.")
                    return "\n".join(lines)

                elif data.get("type") == "clarification":
                    question = data.get("question", "I need more information.")
                    prefilled = data.get("prefilled", {})
                    parts = [question, ""]
                    for key, val in prefilled.items():
                        if val:
                            parts.append(f"- **{key}**: {val}")
                    parts.append("\nPlease confirm or provide more details.")
                    return "\n".join(parts)

        return "I need more information to continue. Please provide details."


# ── Helpers ──────────────────────────────────────────────────

# Nodes that trigger status headers in the stream
_STATUS_NODES = {
    "classify_query": "Understanding your question...",
    "search_agent": "Searching documents...",
    "tier1_routing": "Analyzing document relevance...",
    "tier2_navigation": "Navigating document sections...",
    "tier3_extraction": "Extracting answer...",
    "general_chat": "Responding...",
}


def _sse_chunk(content: str) -> str:
    """Format a content string as an SSE chunk in OpenAI format."""
    return f"data: {json.dumps({'choices': [{'delta': {'content': content}}]})}\n\n"
