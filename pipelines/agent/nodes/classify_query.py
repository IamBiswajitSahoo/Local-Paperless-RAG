"""Query classification node — routes to document_query, follow_up, or general_chat."""

import logging

from langchain_core.messages import HumanMessage, SystemMessage

from agent.llm import get_llm
from agent.prompts.classify import CLASSIFY_SYSTEM, CLASSIFY_USER
from agent.state import RetrievalState

logger = logging.getLogger(__name__)

_VALID_TYPES = {"document_query", "follow_up", "general_chat"}


async def classify_query(state: RetrievalState) -> dict:
    """Classify the user's query to determine the pipeline path."""
    query = state.get("query", "")
    chat_history = state.get("chat_history", [])

    # Format history for the prompt
    if chat_history:
        history_lines = []
        for entry in chat_history[-6:]:  # Last 3 exchanges
            role = entry.get("role", "user")
            content = entry.get("content", "")
            history_lines.append(f"{role}: {content}")
        history_str = "\n".join(history_lines)
    else:
        history_str = "(no prior conversation)"

    llm = get_llm()
    user_msg = CLASSIFY_USER.format(history=history_str, query=query)

    try:
        response = await llm.ainvoke([
            SystemMessage(content=CLASSIFY_SYSTEM),
            HumanMessage(content=user_msg),
        ])
        raw = response.content.strip().lower().replace('"', "").replace("'", "")

        # Extract valid type from response
        for valid in _VALID_TYPES:
            if valid in raw:
                logger.info("Query classified as: %s", valid)
                return {"query_type": valid}

        logger.warning("Unrecognized classification '%s', defaulting to document_query", raw)
    except Exception:
        logger.error("Classification failed, defaulting to document_query")

    return {"query_type": "document_query"}
