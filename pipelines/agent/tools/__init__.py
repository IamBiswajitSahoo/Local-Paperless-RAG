"""Agent tools — eager/deferred split for small LLM tool binding.

Eager tools are bound to the LLM at startup (always available).
Deferred tools are discoverable via ToolSearch and invocable via CallTool.
"""

from .extraction_tools import ExtractDocument
from .file_tools import Edit, Glob, Grep, Read, Write
from .index_tools import DeleteIndex, SearchIndex, UpsertIndex
from .ingest_tools import IngestDocument
from .paperless_tools import DownloadPaperless, SearchPaperless
from .utilities import AskUser, Bash, CallTool, ToolSearch, WebFetch
from .vault_tools import ReadFrontmatter, WriteFrontmatter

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

ALL_TOOLS = EAGER_TOOLS + DEFERRED_TOOLS

__all__ = ["EAGER_TOOLS", "DEFERRED_TOOLS", "ALL_TOOLS"]
