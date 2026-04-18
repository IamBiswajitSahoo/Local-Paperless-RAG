# Tool Implementation Patterns — Reference for Phase 5

Reference patterns extracted from Claude Code's TypeScript tool implementations (`claude-code-main/src/tools/`). Adapted for our Python/LangGraph `@tool` functions.

## Source Tool Mapping

| CC Tool Folder | Our Tool(s) | Phase | Key Takeaway |
|---|---|---|---|
| `FileReadTool/` | `Read` | 5A | offset/limit pagination, mtime tracking for staleness dedup |
| `FileWriteTool/` | `Write` | 5A | staleness guard: reject write if file changed since last Read |
| `FileEditTool/` | `Edit` | 5A | `findActualString` for fuzzy match, `replace_all` flag, patch generation |
| `GlobTool/` | `Glob` | 5A | validate path is directory, truncate at 100 results |
| `GrepTool/` | `Grep` | 5A | ripgrep with `--hidden --max-columns 500`, 3 output modes, head_limit pagination |
| `BashTool/` | `Bash` | 5F | command blocklist, timeout cap, sandbox detection |
| `WebFetchTool/` | `WebFetch` | 5F | URL validation, markdown conversion, content size cap |
| `ToolSearchTool/` | `ToolSearch` | 5F | `select:Name` direct lookup + keyword scoring (name 10pt, hint 4pt, desc 2pt) |

## Architecture: 4 Layers (replicate 2, skip 2)

CC tools have: Schema → Validation → Execution → UI Rendering.

**Replicate:**
1. **Schema** — CC uses Zod `z.strictObject()`. We use Pydantic `BaseModel` with `Field(description=...)`.
2. **Execution** — CC's `call(input, context)` → `{data}`. We use `@tool` async functions returning Pydantic models or dicts.

**Simplify:**
3. **Validation** — CC has `validateInput()` then `checkPermissions()` then `call()`. We collapse to a single `validate_vault_path()` check at the start of `call()` — no interactive permission UI needed.

**Skip:**
4. **UI Rendering** — CC has React JSX for terminal display. Agent sees text only; not needed.

## Pattern 1: Path Scoping (all file tools)

CC scopes to `getCwd()`. We scope to `$VAULT_ROOT`:

```python
from pathlib import Path
import os

def validate_vault_path(path: str) -> Path:
    vault = Path(os.environ["VAULT_ROOT"]).resolve()
    resolved = (vault / path).resolve() if not Path(path).is_absolute() else Path(path).resolve()
    if not resolved.is_relative_to(vault):
        raise ValueError(f"Path escapes vault: {path}")
    return resolved
```

Every file tool calls this first. Reject `../` escapes, symlink escapes, absolute paths outside vault.

## Pattern 2: Staleness Guard (Edit, Write)

CC tracks `readFileState: Map<path, {content, timestamp, offset, limit}>`. Before Edit/Write:
1. Check file was previously Read (reject "file not read yet")
2. Check mtime hasn't changed since Read (reject "file modified since read")
3. After successful write, update the state with new mtime

For us — simpler dict in tool context:

```python
read_state: dict[str, ReadStateEntry]  # path → {mtime, content_hash}

@dataclass
class ReadStateEntry:
    mtime: float
    content_hash: str | None = None
```

FileEditTool also does a content comparison fallback when mtime changes but content is identical (Windows cloud sync edge case). We can skip this — Linux/macOS only.

## Pattern 3: Edit Algorithm (FileEditTool/utils.ts)

Core logic from `applyEditToFile()`:
- `replace_all=True` → `content.replace(old, new)` for all occurrences
- `replace_all=False` → `content.replace(old, new, 1)` (first occurrence only)
- When deleting (new_string=""): if `old_string` doesn't end with `\n` but `old_string + '\n'` exists, strip the trailing newline too

Validation from `findActualString()`:
- Try exact match first
- If no match, try with curly→straight quote normalization (skip for us — vault files are LLM-generated, no curly quotes)

Uniqueness check: if `old_string` matches >1 location and `replace_all=False`, reject with count of matches.

## Pattern 4: Read with Pagination (FileReadTool)

CC's Read supports `offset` (1-based line number) and `limit` (line count). Key details:
- Returns `{content, line_count, total_lines, start_line}`
- Formats output with line numbers: `"1\tcontent of line 1\n2\tcontent of line 2"`
- Dedup: if same file+range was read before and mtime unchanged, return stub "file unchanged"
- Max file size check before reading (prevent OOM)

## Pattern 5: Grep Output Modes (GrepTool)

Three modes matching ripgrep flags:
- `files_with_matches` (default, `-l`) — list of file paths, sorted by mtime
- `content` (`-n`) — matching lines with line numbers, context lines via `-A/-B/-C`
- `count` (`-c`) — `filename:count` per file + total summary

All modes support `head_limit` (default 250) and `offset` for pagination. Apply limit *before* path relativization to avoid wasted work.

## Pattern 6: ToolSearch Deferred Loading (ToolSearchTool)

Two query modes:
- `select:ToolA,ToolB` — direct name lookup, returns tool schemas
- Keyword search — score each deferred tool:
  - Tool name part match: 10 points
  - `searchHint` match: 4 points  
  - Description/prompt match: 2 points
  - Return top N by score

For us: register all 15 tools, mark eager vs deferred per Phase 5G plan.

## Pattern 7: Bash Sandboxing (BashTool)

CC has extensive command analysis (AST parsing, blocklists, security checks). For our simpler case:
- Blocklist: `rm -rf`, `mkfs`, `dd`, `shutdown`, `reboot`, etc.
- Timeout cap: 120s max (CC default), configurable
- Working directory: set to `$VAULT_ROOT`
- Capture stdout + stderr separately

## What CC Does That We Skip

| CC Pattern | Reason to Skip |
|---|---|
| UNC path security checks | macOS/Linux only |
| LSP notifications on edit | No IDE integration |
| File history / backup system | Git handles this |
| React UI rendering | Agent sees text |
| Permission rules / deny rules | Single-user local tool |
| Analytics / telemetry | Not needed |
| Quote de-sanitization | CC API-specific |
| Image/PDF/notebook in Read | Our Read is vault-text only |
| macOS screenshot path workaround | Not relevant |

## Recommended Python Tool Structure

```python
# pipelines/agent/tools/file_tools.py

from pydantic import BaseModel, Field
from langchain_core.tools import tool

class ReadInput(BaseModel):
    file_path: str = Field(description="Path relative to vault root")
    offset: int | None = Field(default=None, ge=0, description="Line number to start from (0-based)")
    limit: int | None = Field(default=None, gt=0, description="Max lines to read")

class ReadOutput(BaseModel):
    content: str
    line_count: int
    total_lines: int
    start_line: int

@tool(args_schema=ReadInput)
async def read(file_path: str, offset: int | None = None, limit: int | None = None) -> dict:
    """Read a file from the vault. Returns content with line numbers."""
    abs_path = validate_vault_path(file_path)
    # ... read logic with offset/limit ...
    # ... update read_state for staleness tracking ...
    return ReadOutput(...).model_dump()
```

## Shared Utility Modules to Build

| Module | Inspired By | Purpose |
|---|---|---|
| `tools/_vault.py` | CC `expandPath()` + `getCwd()` | `validate_vault_path()`, path resolution |
| `tools/_state.py` | CC `readFileState` | `ReadState` dict for staleness tracking across tool calls |
| `tools/_edit.py` | CC `FileEditTool/utils.ts` | `apply_edit()`, uniqueness check |
| `tools/_search.py` | CC ripgrep wrapper | `run_ripgrep()` with default flags |
