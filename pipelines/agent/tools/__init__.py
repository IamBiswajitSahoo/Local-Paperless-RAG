"""Agent tools — per-node tool groups for tool-driven routing.

MAIN_TOOLS: bound to the main agent (read-only vault search + routing signals).
MAIN_DEFERRED: discoverable via ToolSearch in the main agent.
INGEST_TOOLS: bound to the ingest subgraph (download → extract → ingest).
WEB_TOOLS: bound to the web search subgraph.
ALL_TOOLS: union for ToolSearch registry population.

Legacy EAGER_TOOLS / DEFERRED_TOOLS kept for backward compat until graph.py
is rewritten in Phase 7E.
"""

from .extraction_tools import ExtractDocument
from .file_tools import Edit, Glob, Grep, Read, Write
from .index_tools import DeleteIndex, SearchIndex, UpsertIndex
from .ingest_tools import IngestDocument
from .paperless_tools import DownloadPaperless, PreviewDocument, SearchPaperless
from .routing_tools import RequestIngest, RequestWebSearch
from .utilities import AskUser, Bash, CallTool, ToolSearch, WebFetch
from .vault_tools import ReadFrontmatter, WriteFrontmatter

# ── Per-node tool groups (Phase 7) ─────────────────────────────

MAIN_TOOLS = [
    SearchIndex,
    Read,
    ReadFrontmatter,
    Grep,
    Glob,
    SearchPaperless,
    PreviewDocument,
    RequestIngest,
    RequestWebSearch,
    AskUser,
    ToolSearch,
    CallTool,
]

MAIN_DEFERRED = [
    Bash,
]

INGEST_TOOLS = [
    DownloadPaperless,
    ExtractDocument,
    IngestDocument,
    SearchIndex,
    AskUser,
]

WEB_TOOLS = [
    WebFetch,
    AskUser,
]

# ── Legacy groups (used by current graph.py until Phase 7E) ────

EAGER_TOOLS = [
    SearchIndex,
    Read,
    Grep,
    ToolSearch,
    CallTool,
    AskUser,
]

DEFERRED_TOOLS = [
    SearchPaperless,
    ReadFrontmatter,
    Glob,
    DownloadPaperless,
    ExtractDocument,
    IngestDocument,
    Write,
    WriteFrontmatter,
    Edit,
    UpsertIndex,
    DeleteIndex,
    Bash,
    WebFetch,
]

ALL_TOOLS = list({t for group in [MAIN_TOOLS, MAIN_DEFERRED, INGEST_TOOLS, WEB_TOOLS] for t in group})

__all__ = [
    "MAIN_TOOLS", "MAIN_DEFERRED", "INGEST_TOOLS", "WEB_TOOLS",
    "EAGER_TOOLS", "DEFERRED_TOOLS", "ALL_TOOLS",
]
