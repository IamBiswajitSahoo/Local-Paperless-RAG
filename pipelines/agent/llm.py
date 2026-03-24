"""Shared LLM factory — single source of truth for Ollama configuration.

Auto-detects the model's max context length from Ollama on first use,
then applies a safe usage fraction to avoid quality degradation in long contexts.
"""

import logging
import os

import httpx
from langchain_ollama import ChatOllama

logger = logging.getLogger(__name__)

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
LLM_MODEL = os.getenv("LLM_MODEL", "gpt-oss:20b")

# What fraction of the model's max context to actually use.
# Local models degrade ("lost in the middle") well before hitting the hard limit.
# 0.4 (40%) is a safe default for 7B-20B parameter models.
LLM_CONTEXT_FRACTION = float(os.getenv("LLM_CONTEXT_FRACTION", "0.4"))

_MIN_EFFECTIVE_CTX = 4096
_DEFAULT_MAX_CTX = 4096

# Per-model cache: {model_name: (max_ctx, effective_ctx)}
_context_cache: dict[str, tuple[int, int]] = {}


def get_model_context_length(model: str | None = None) -> int:
    """Query the model's max context length from Ollama, cached per model."""
    model = model or LLM_MODEL

    if model in _context_cache:
        return _context_cache[model][0]

    max_ctx = _DEFAULT_MAX_CTX
    try:
        resp = httpx.post(
            f"{OLLAMA_URL}/api/show",
            json={"model": model},
            timeout=15.0,
        )
        resp.raise_for_status()
        model_info = resp.json().get("model_info", {})

        # Key format: "<architecture>.context_length" — model-agnostic
        for key, value in model_info.items():
            if key.endswith(".context_length"):
                max_ctx = int(value)
                break
        else:
            logger.warning("No context_length in model_info for %s, using default %d", model, _DEFAULT_MAX_CTX)
    except Exception:
        logger.warning("Failed to query model info for %s, using default %d", model, _DEFAULT_MAX_CTX)

    effective = max(int(max_ctx * LLM_CONTEXT_FRACTION), _MIN_EFFECTIVE_CTX)
    _context_cache[model] = (max_ctx, effective)

    logger.info(
        "Model %s: max context %d tokens, effective %d tokens (%.0f%%)",
        model, max_ctx, effective, LLM_CONTEXT_FRACTION * 100,
    )
    return max_ctx


def get_effective_context(model: str | None = None) -> int:
    """Get the safe effective context length for the model (max * fraction, min 4096)."""
    model = model or LLM_MODEL

    # Ensure cache is populated
    if model not in _context_cache:
        get_model_context_length(model)

    return _context_cache[model][1]


def get_llm(temperature: float = 0, num_ctx: int | None = None, thinking: bool = False) -> ChatOllama:
    """Create a ChatOllama instance with the project-wide defaults.

    Args:
        temperature: Sampling temperature (0 = deterministic).
        num_ctx: Override context window size. If None, uses auto-detected effective context.
        thinking: Enable the model's native thinking/reasoning mode.
    """
    ctx = num_ctx or get_effective_context()
    kwargs: dict = {
        "base_url": OLLAMA_URL,
        "model": LLM_MODEL,
        "temperature": temperature,
        "num_ctx": ctx,
    }
    if thinking:
        kwargs["reasoning"] = True
    return ChatOllama(**kwargs)


def get_structured_llm(schema, temperature: float = 0, num_ctx: int | None = None):
    """Create a ChatOllama with structured output bound to the given Pydantic schema."""
    return get_llm(temperature, num_ctx=num_ctx).with_structured_output(schema, method="json_schema")
