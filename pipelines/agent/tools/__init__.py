"""Agent tools — per-node tool groups for tool-driven routing.

MAIN_TOOLS: bound to the main agent (read-only vault search + routing signals).
MAIN_DEFERRED: discoverable via ToolSearch in the main agent.
INGEST_TOOLS: bound to the ingest subgraph (download → extract → ingest).
WEB_TOOLS: bound to the web search subgraph.
ALL_TOOLS: union for ToolSearch registry population.
"""

from .extraction_tools import ExtractDocument
from .file_tools import Edit, Glob, Grep, Read, Write
from .index_tools import DeleteIndex, SearchIndex, UpsertIndex
from .ingest_tools import IngestDocument
from .paperless_tools import DownloadPaperless, PreviewDocument, SearchPaperless
from .routing_tools import RequestIngest, RequestWebSearch
from .utilities import AskUser, Bash, CallTool, ToolSearch, WebFetch
from .vault_tools import ReadFrontmatter, WriteFrontmatter

# ── Per-node tool groups ──────────────────────────────────────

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

_seen: set[str] = set()
ALL_TOOLS: list = []
for _group in [MAIN_TOOLS, MAIN_DEFERRED, INGEST_TOOLS, WEB_TOOLS]:
    for _t in _group:
        if _t.name not in _seen:
            _seen.add(_t.name)
            ALL_TOOLS.append(_t)

__all__ = [
    "MAIN_TOOLS", "MAIN_DEFERRED", "INGEST_TOOLS", "WEB_TOOLS", "ALL_TOOLS",
]
