"""General chat node — direct LLM response for non-RAG queries."""

import logging

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from agent.llm import get_llm
from agent.state import RetrievalState

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = """\
You are a helpful assistant for a document management system powered by paperless-ngx.
You can help users find and retrieve information from their documents.
Be friendly and concise. If the user asks something that requires searching documents,
let them know they can ask you to find specific documents."""


async def general_chat(state: RetrievalState) -> dict:
    """Handle general conversation without invoking the RAG pipeline."""
    query = state.get("query", "")
    chat_history = state.get("chat_history", [])

    llm = get_llm()

    messages = [SystemMessage(content=_SYSTEM_PROMPT)]

    # Include recent chat history for conversational context
    for entry in chat_history[-6:]:
        role = entry.get("role", "user")
        content = entry.get("content", "")
        if role == "user":
            messages.append(HumanMessage(content=content))
        elif role == "assistant":
            messages.append(AIMessage(content=content))

    messages.append(HumanMessage(content=query))

    response = await llm.ainvoke(messages)

    return {
        "final_answer": response.content,
        "reasoning_trace": [{"tier": 0, "type": "general_chat"}],
    }
