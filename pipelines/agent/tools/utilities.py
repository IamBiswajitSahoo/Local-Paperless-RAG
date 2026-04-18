"""Phase 5F — Utility tools: Bash, WebFetch, ToolSearch, CallTool.

Bash: sandboxed shell execution with command blocklist and timeout cap.
WebFetch: HTTP fetch proxied through Crawl4AI for markdown conversion.
ToolSearch: runtime tool discovery via name/keyword scoring.
CallTool: proxy that dispatches to deferred tools by name.
"""

import asyncio
import json
import logging
import os
import re

import httpx
from langchain_core.tools import tool

logger = logging.getLogger(__name__)

# ── Bash configuration ──────────────────────────────────────────

_BASH_TIMEOUT_MAX = 120

_BASH_BLOCKED_PATTERNS: list[re.Pattern] = [
    re.compile(r"\brm\s+.*-\s*[^\s]*r[^\s]*f", re.IGNORECASE),
    re.compile(r"\brm\s+-rf\b", re.IGNORECASE),
    re.compile(r"\bmkfs\b", re.IGNORECASE),
    re.compile(r"\bdd\s+", re.IGNORECASE),
    re.compile(r"\bshutdown\b", re.IGNORECASE),
    re.compile(r"\breboot\b", re.IGNORECASE),
    re.compile(r"\binit\s+[0-6]\b", re.IGNORECASE),
    re.compile(r"\bsystemctl\s+(halt|poweroff|reboot)\b", re.IGNORECASE),
    re.compile(r">\s*/dev/sd[a-z]", re.IGNORECASE),
    re.compile(r"\bchmod\s+.*777\b", re.IGNORECASE),
    re.compile(r"\bchown\s+-R\b", re.IGNORECASE),
    re.compile(r"\b:()\s*\{\s*:\|:\s*&\s*\}\s*;", re.IGNORECASE),  # fork bomb
]


def _is_blocked_command(command: str) -> str | None:
    """Return a reason string if the command is blocked, else None."""
    for pattern in _BASH_BLOCKED_PATTERNS:
        if pattern.search(command):
            return f"Blocked: command matches destructive pattern '{pattern.pattern}'"
    return None


# ── WebFetch configuration ───────────────────────────────────────

_WEBFETCH_CONTENT_MAX = 200_000  # chars


def _get_crawl4ai_url() -> str:
    url = os.getenv("CRAWL4AI_URL", "")
    if not url:
        raise RuntimeError("CRAWL4AI_URL environment variable is not set")
    return url.rstrip("/")


# ── ToolSearch configuration ─────────────────────────────────────

_tool_registry: list[dict] = []


def register_tools_for_search(tools: list) -> None:
    """Populate the ToolSearch registry from a list of LangChain tools."""
    _tool_registry.clear()
    for t in tools:
        entry = {
            "name": t.name,
            "description": t.description or "",
        }
        if hasattr(t, "args_schema") and t.args_schema:
            schema = t.args_schema.schema() if hasattr(t.args_schema, "schema") else {}
            entry["parameters"] = schema.get("properties", {})
        else:
            entry["parameters"] = {}
        _tool_registry.append(entry)


# ── CallTool configuration ──────────────────────────────────────

_callable_registry: dict[str, object] = {}


def register_callable_tools(tools: list) -> None:
    """Populate the CallTool dispatch registry from LangChain tools."""
    _callable_registry.clear()
    for t in tools:
        _callable_registry[t.name] = t


def _score_tool(entry: dict, keywords: list[str]) -> int:
    """Score a tool against search keywords."""
    score = 0
    name_lower = entry["name"].lower()
    desc_lower = entry["description"].lower()
    for kw in keywords:
        kw_lower = kw.lower()
        if kw_lower in name_lower:
            score += 10
        if kw_lower in desc_lower:
            score += 2
    return score


# ── Tool implementations ────────────────────────────────────────


@tool
async def Bash(command: str, timeout: int = 30) -> dict:
    """Execute a shell command in a sandboxed environment.

    Runs the command with working directory set to $VAULT_ROOT.
    Destructive commands (rm -rf, mkfs, dd, shutdown, etc.) are blocked.
    Timeout is capped at 120 seconds.

    Args:
        command: Shell command to execute.
        timeout: Max seconds to wait (default 30, max 120).

    Returns:
        Dict with stdout, stderr, and exit_code.
    """
    if not command.strip():
        raise ValueError("command must not be empty")

    blocked = _is_blocked_command(command)
    if blocked:
        raise ValueError(blocked)

    timeout = min(max(timeout, 1), _BASH_TIMEOUT_MAX)

    vault_root = os.environ.get("VAULT_ROOT", ".")
    logger.info("Bash: %s (timeout=%ds)", command, timeout)

    try:
        proc = await asyncio.create_subprocess_shell(
            command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=vault_root,
        )
        stdout, stderr = await asyncio.wait_for(
            proc.communicate(), timeout=timeout
        )
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return {
            "stdout": "",
            "stderr": f"Command timed out after {timeout}s",
            "exit_code": -1,
        }

    return {
        "stdout": stdout.decode(errors="replace"),
        "stderr": stderr.decode(errors="replace"),
        "exit_code": proc.returncode,
    }


@tool
async def WebFetch(url: str) -> dict:
    """Fetch a web page via Crawl4AI and return its content as markdown.

    Proxied through the Crawl4AI service on TrueNAS ($CRAWL4AI_URL).
    Content is truncated to 200k characters.

    Args:
        url: The URL to fetch.

    Returns:
        Dict with status, content (markdown), and content_type.
    """
    if not url.strip():
        raise ValueError("url must not be empty")

    crawl4ai_url = _get_crawl4ai_url()

    async with httpx.AsyncClient(timeout=60.0) as client:
        response = await client.post(
            f"{crawl4ai_url}/crawl",
            json={
                "urls": [url],
                "priority": 8,
            },
        )
        response.raise_for_status()
        data = response.json()

    results = data.get("results", [])
    if not results:
        raise RuntimeError(f"Crawl4AI returned no results for {url}")
    result = results[0]

    md_field = result.get("markdown", "")
    if isinstance(md_field, dict):
        markdown = md_field.get("raw_markdown", "")
    else:
        markdown = md_field or ""

    if len(markdown) > _WEBFETCH_CONTENT_MAX:
        markdown = markdown[:_WEBFETCH_CONTENT_MAX] + "\n\n[...truncated]"

    return {
        "status": result.get("status_code", 200),
        "content": markdown,
    }


@tool
async def ToolSearch(query: str, limit: int = 5) -> dict:
    """Search for available tools by name or keyword.

    Two query modes:
    - 'select:ToolA,ToolB' — direct lookup by exact tool names.
    - Keywords — scores tools by name match (10pts) and description match (2pts).

    Used for deferred tool loading — the agent discovers tools at runtime
    instead of loading all tool schemas upfront.

    Args:
        query: Tool name(s) with 'select:' prefix, or search keywords.
        limit: Max results for keyword search (default 5).

    Returns:
        Dict with tools (list of {name, description, parameters}) and count.
    """
    if not query.strip():
        raise ValueError("query must not be empty")

    limit = min(max(limit, 1), 20)

    if query.startswith("select:"):
        names = [n.strip() for n in query[7:].split(",") if n.strip()]
        name_set = {n.lower() for n in names}
        matches = [
            e for e in _tool_registry if e["name"].lower() in name_set
        ]
        return {"tools": matches, "count": len(matches)}

    keywords = query.split()
    scored = []
    for entry in _tool_registry:
        s = _score_tool(entry, keywords)
        if s > 0:
            scored.append((s, entry))

    scored.sort(key=lambda x: x[0], reverse=True)
    matches = [e for _, e in scored[:limit]]

    return {"tools": matches, "count": len(matches)}


@tool
async def CallTool(name: str, tool_args: str = "{}") -> dict:
    """Invoke a deferred tool by name with JSON-encoded arguments.

    Use ToolSearch first to discover a tool's schema, then call it
    through this proxy. Only deferred tools are callable — eager tools
    (SearchIndex, SearchPaperless, Read, ReadFrontmatter, Glob, Grep)
    should be called directly.

    Args:
        name: Exact tool name (e.g. "DownloadPaperless", "ExtractDocument").
        tool_args: JSON string of keyword arguments for the tool.

    Returns:
        The tool's return value (dict).
    """
    if not name.strip():
        raise ValueError("name must not be empty")

    tool_fn = _callable_registry.get(name)
    if tool_fn is None:
        available = sorted(_callable_registry.keys())
        raise ValueError(
            f"Unknown tool '{name}'. Available: {', '.join(available)}"
        )

    try:
        parsed = json.loads(tool_args) if isinstance(tool_args, str) else tool_args
    except json.JSONDecodeError as e:
        raise ValueError(f"Invalid JSON in tool_args: {e}") from e

    if not isinstance(parsed, dict):
        raise ValueError("tool_args must be a JSON object (dict)")

    return await tool_fn.ainvoke(parsed)
