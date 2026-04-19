"""Open WebUI Pipeline — Paperless RAG Agent.

Connects the simplified LangGraph ReAct agent to Open WebUI via an
OpenAI-compatible streaming API.
"""

import hashlib
import json
import logging
import os
import time
import uuid
from datetime import datetime
from typing import AsyncGenerator
from zoneinfo import ZoneInfo

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.types import Command

from agent.prompts.decomposition import AGENT_SYSTEM_PROMPT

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

        await run_migrations()

        dsn = os.getenv("POSTGRES_DSN", "")
        pg_dsn = dsn.replace("postgresql+asyncpg://", "postgresql://")

        pool = AsyncConnectionPool(
            conninfo=pg_dsn, open=False, kwargs={"autocommit": True},
        )
        await pool.open()
        self.checkpointer = AsyncPostgresSaver(pool)
        await self.checkpointer.setup()

        await pool.close()
        pool = AsyncConnectionPool(conninfo=pg_dsn, open=False)
        await pool.open()
        self.checkpointer = AsyncPostgresSaver(pool)

        self.graph = compile_graph(checkpointer=self.checkpointer)
        logger.info("Paperless RAG pipeline started")

    async def on_shutdown(self):
        """Close checkpointer connections."""
        if self.checkpointer and hasattr(self.checkpointer, "conn"):
            await self.checkpointer.conn.close()
        logger.info("Paperless RAG pipeline stopped")

    async def pipe(self, body: dict) -> AsyncGenerator[str, None]:
        """Process a chat completion request and stream the response."""
        messages = body.get("messages", [])
        chat_id = body.get("chat_id") or body.get("session_id")
        if not chat_id:
            first_msg = next(
                (m["content"] for m in messages if m.get("role") == "user"), ""
            )
            chat_id = hashlib.sha256(first_msg.encode()).hexdigest()[:16]

        config = {"configurable": {"thread_id": chat_id}}
        chunk_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"

        # Check for interrupted state from a previous turn
        user_messages = [m for m in messages if m.get("role") == "user"]
        latest_query = user_messages[-1]["content"] if user_messages else ""

        state = await self.graph.aget_state(config)
        is_interrupted = bool(state and state.next)

        if is_interrupted:
            graph_input = Command(resume=latest_query)
        else:
            graph_input = self._build_graph_input(messages, config)

        # Stream LLM tokens
        think_open = False
        answer_streamed = False

        async for event in self.graph.astream_events(
            graph_input, config=config, version="v2"
        ):
            kind = event.get("event", "")
            name = event.get("name", "")

            if kind == "on_chat_model_stream" and name != "tool_node":
                chunk = event.get("data", {}).get("chunk")
                if not chunk:
                    continue

                # Stream reasoning tokens inside <think> tags
                reasoning = None
                if hasattr(chunk, "additional_kwargs"):
                    reasoning = chunk.additional_kwargs.get("reasoning_content")
                if reasoning and isinstance(reasoning, str):
                    if not think_open:
                        yield _sse_chunk("<think>\n", chunk_id)
                        think_open = True
                    yield _sse_chunk(reasoning, chunk_id)

                # Stream main content
                if hasattr(chunk, "content") and chunk.content:
                    text = chunk.content
                    if isinstance(text, str) and text:
                        if think_open:
                            yield _sse_chunk("\n</think>\n\n", chunk_id)
                            think_open = False
                        yield _sse_chunk(text, chunk_id)
                        answer_streamed = True

            # Show tool calls as code-formatted annotations inside think block
            elif kind == "on_tool_start":
                if not think_open:
                    yield _sse_chunk("<think>\n", chunk_id)
                    think_open = True
                tool_label = _TOOL_LABELS.get(name, name)
                tool_input = event.get("data", {}).get("input", {})
                if isinstance(tool_input, dict):
                    args_str = ", ".join(f"{k}={v!r}" for k, v in tool_input.items())
                else:
                    args_str = str(tool_input)
                yield _sse_chunk(f"\n`>> {tool_label}({args_str})`\n", chunk_id)

        # Close think if still open
        if think_open:
            yield _sse_chunk("\n</think>\n\n", chunk_id)

        # Check if graph was interrupted (AskUser tool)
        state = await self.graph.aget_state(config)
        if state.next:
            for task in state.tasks:
                if hasattr(task, "interrupts") and task.interrupts:
                    payload = task.interrupts[0].value
                    question = payload.get("question", "")
                    options = payload.get("options")
                    if think_open:
                        yield _sse_chunk("\n</think>\n\n", chunk_id)
                        think_open = False
                    text = question
                    if options:
                        text += "\n\n" + "\n".join(
                            f"{i + 1}. {o}" for i, o in enumerate(options)
                        )
                    yield _sse_chunk(text, chunk_id)
                    answer_streamed = True
                    break

        # Fallback: get answer from final state if nothing was streamed
        if not answer_streamed:
            msgs = state.values.get("messages", [])
            if msgs:
                last = msgs[-1]
                if isinstance(last, AIMessage) and last.content:
                    yield _sse_chunk(last.content, chunk_id)

        yield _sse_done(chunk_id)

    def _build_graph_input(self, messages: list[dict], config: dict) -> dict:  # noqa: ARG002
        """Build graph input from Open WebUI messages."""
        # Extract the latest user message
        user_messages = [m for m in messages if m.get("role") == "user"]
        latest_query = user_messages[-1]["content"] if user_messages else ""

        # Build the message list: system prompt with current date/time + conversation history
        tz = ZoneInfo(os.getenv("TZ", "Asia/Kolkata"))
        now = datetime.now(tz)
        time_context = (
            f"\n\nCURRENT DATE/TIME: {now.strftime('%A, %d %B %Y, %I:%M %p')} "
            f"({now.strftime('%Z')})"
        )
        msg_list = [SystemMessage(content=AGENT_SYSTEM_PROMPT + time_context)]

        # Add conversation history (all but the last user message)
        for m in messages[:-1]:
            role = m.get("role")
            content = m.get("content", "")
            if role == "user":
                msg_list.append(HumanMessage(content=content))
            elif role == "assistant":
                msg_list.append(AIMessage(content=content))

        msg_list.append(HumanMessage(content=latest_query))

        return {"messages": msg_list}


# ── Helpers ──────────────────────────────────────────────────

_TOOL_LABELS = {
    "search_database": "Search Database",
    "search_paperless": "Search Paperless",
    "preview_document": "Preview Document",
}


def _sse_chunk(content: str, chunk_id: str = "", model: str = "paperless-rag") -> str:
    """Format a content string as an SSE chunk in OpenAI format."""
    payload = {
        "id": chunk_id or f"chatcmpl-{uuid.uuid4().hex[:12]}",
        "object": "chat.completion.chunk",
        "created": int(time.time()),
        "model": model,
        "choices": [
            {"index": 0, "delta": {"content": content}, "logprobs": None, "finish_reason": None}
        ],
    }
    return f"data: {json.dumps(payload)}\n\n"


def _sse_done(chunk_id: str = "", model: str = "paperless-rag") -> str:
    """Format the final SSE chunk with finish_reason and [DONE]."""
    payload = {
        "id": chunk_id or f"chatcmpl-{uuid.uuid4().hex[:12]}",
        "object": "chat.completion.chunk",
        "created": int(time.time()),
        "model": model,
        "choices": [
            {"index": 0, "delta": {}, "logprobs": None, "finish_reason": "stop"}
        ],
    }
    return f"data: {json.dumps(payload)}\n\ndata: [DONE]\n\n"
