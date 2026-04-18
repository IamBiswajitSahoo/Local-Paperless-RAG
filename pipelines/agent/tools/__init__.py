"""Agent tools — eager/deferred split for small LLM tool binding.

Eager tools are bound to the LLM at startup (always available).
Deferred tools are discoverable via ToolSearch and invocable via CallTool.
"""

from .extraction_tools import ExtractDocument
from .file_tools import Edit, Glob, Grep, Read, Write
from .index_tools import DeleteIndex, SearchIndex, UpsertIndex
from .paperless_tools import DownloadPaperless, SearchPaperless
from .utilities import Bash, CallTool, ToolSearch, WebFetch
from .vault_tools import ReadFrontmatter, WriteFrontmatter

EAGER_TOOLS = [
    SearchIndex,
    SearchPaperless,
    Read,
    ReadFrontmatter,
    Glob,
    Grep,
    ToolSearch,
    CallTool,
]

DEFERRED_TOOLS = [
    DownloadPaperless,
    ExtractDocument,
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
