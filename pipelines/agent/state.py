"""LangGraph AgentState for the RAG pipeline with tool-driven routing."""

import operator
from typing import Annotated, TypedDict

from langchain_core.messages import BaseMessage


class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], operator.add]
    route_to: str
