"""Request-scoped context variables for the agent."""

import contextvars
import os

# Base URL for preview image links, set per-request from the incoming HTTP headers.
# Falls back to PIPELINES_URL env var if not set (e.g. during testing).
_preview_base_url: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "_preview_base_url", default=None
)


def set_preview_base_url(url: str) -> None:
    _preview_base_url.set(url.rstrip("/"))


def get_preview_base_url() -> str:
    url = _preview_base_url.get()
    if url:
        return url
    return os.getenv("PIPELINES_URL", "http://localhost:9099").rstrip("/")
