"""Shared LLM factory — single source of truth for Ollama configuration."""

import os

from langchain_ollama import ChatOllama

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
LLM_MODEL = os.getenv("LLM_MODEL", "gpt-oss:20b")


def get_llm(temperature: float = 0) -> ChatOllama:
    """Create a ChatOllama instance with the project-wide defaults."""
    return ChatOllama(base_url=OLLAMA_URL, model=LLM_MODEL, temperature=temperature)


def get_structured_llm(schema, temperature: float = 0):
    """Create a ChatOllama with structured output bound to the given Pydantic schema."""
    return get_llm(temperature).with_structured_output(schema, method="json_schema")
