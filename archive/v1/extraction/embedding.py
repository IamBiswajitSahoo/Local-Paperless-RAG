"""Text embedding via Ollama nomic-embed-text."""

import logging
import os

import httpx

logger = logging.getLogger(__name__)

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
EMBED_MODEL = os.getenv("EMBED_MODEL", "nomic-embed-text")


async def embed_text(text: str) -> list[float] | None:
    """Generate a 768-dim embedding for the given text via Ollama.

    Returns None on failure so callers can gracefully skip embedding.
    """
    if not text.strip():
        return None

    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(
                f"{OLLAMA_URL}/api/embed",
                json={"model": EMBED_MODEL, "input": text},
            )
            resp.raise_for_status()
            embeddings = resp.json().get("embeddings", [])
            return embeddings[0] if embeddings else None
    except Exception:
        logger.warning("Failed to generate embedding, skipping")
        return None


async def embed_texts(texts: list[str]) -> list[list[float] | None]:
    """Generate embeddings for multiple texts. Returns None for failures."""
    results = []
    for text in texts:
        results.append(await embed_text(text))
    return results
