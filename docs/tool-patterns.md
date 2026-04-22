# Tool Implementation Patterns

Reference patterns for the `@tool` functions in `pipelines/agent/tools/`. Originally extracted from Claude Code's TypeScript tool implementations, adapted for Python/LangGraph.

## Source Tool Mapping

| CC Tool | Our Tool(s) | Status |
|---------|-------------|--------|
| `FileReadTool/` | `Read` | Implemented (`file_tools.py`) |
| `FileWriteTool/` | `Write` | Implemented (`file_tools.py`) |
| `FileEditTool/` | `Edit` | Implemented (`file_tools.py`) |
| `GlobTool/` | `Glob` | Implemented (`file_tools.py`) |
| `GrepTool/` | `Grep` | Implemented (`file_tools.py`) |
| `BashTool/` | `Bash` | Implemented (`utilities.py`) |
| `WebFetchTool/` | `WebFetch` | Implemented (`utilities.py`) |
| `ToolSearchTool/` | `ToolSearch` | Implemented (`utilities.py`) |

## Architecture: 4 Layers (replicate 2, skip 2)

CC tools have: Schema → Validation → Execution → UI Rendering.

**Replicate:**
1. **Schema** — CC uses Zod. We use `@tool` with type annotations and `Field(description=...)`.
2. **Execution** — CC's `call(input, context)` → `{data}`. We use `@tool` async functions returning dicts.

**Simplify:**
3. **Validation** — CC has `validateInput()` then `checkPermissions()` then `call()`. We collapse to a single `validate_vault_path()` check — no interactive permission UI needed.

**Skip:**
4. **UI Rendering** — CC has React JSX for terminal display. Agent sees text only; not needed.

## Pattern 1: Path Scoping (all file tools) — Implemented

All file tools scope to `$VAULT_ROOT` via `tools/_vault.py`:

```python
def validate_vault_path(path: str) -> Path:
    vault = get_vault_root()
    resolved = (vault / path).resolve() if not Path(path).is_absolute() else Path(path).resolve()
    if not resolved.is_relative_to(vault):
        raise ValueError(f"Path escapes vault: {path}")
    return resolved
```

Rejects `../` escapes, symlink escapes, absolute paths outside vault.

## Pattern 2: Staleness Guard (Edit, Write) — Implemented

Implemented in `tools/_state.py`. Before Edit/Write:
1. Check file was previously Read (reject "file not read yet")
2. Check mtime hasn't changed since Read (reject "file modified since read")
3. After successful write, update the state with new mtime

## Pattern 3: Edit Algorithm (Edit tool) — Implemented

Implemented in `tools/_edit.py`:
- `replace_all=True` → replace all occurrences
- `replace_all=False` → first occurrence only
- Uniqueness check: if `old_string` matches >1 location and `replace_all=False`, reject with count
- When deleting (new_string=""): strip trailing newline if appropriate

## Pattern 4: Read with Pagination

Read supports `offset` (0-based line number) and `limit` (line count):
- Returns `{content, line_count, total_lines, start_line}`
- Formats output with line numbers
- Max file size check before reading

## Pattern 5: Grep Output Modes

Three modes matching ripgrep flags:
- `files_with_matches` (default) — list of file paths
- `content` — matching lines with line numbers
- `count` — `filename:count` per file + total

Falls back to Python `re` when ripgrep is not installed.

## Pattern 6: ToolSearch Deferred Loading

Two query modes:
- `select:ToolA,ToolB` — direct name lookup, returns tool schemas
- Keyword search — score each tool: name match 10pts, description match 2pts

Registry populated at graph build time via `register_tools_for_search(ALL_TOOLS)`.

## Pattern 7: Bash Sandboxing

- Blocklist: `rm -rf`, `mkfs`, `dd`, `shutdown`, `reboot`, fork bombs, etc.
- Timeout cap: 120s max, configurable per call
- Working directory: set to `$VAULT_ROOT`
- Capture stdout + stderr separately

## Shared Utility Modules

| Module | Purpose |
|--------|---------|
| `tools/_vault.py` | `validate_vault_path()`, `get_vault_root()`, `append_vault_log()` |
| `tools/_state.py` | `ReadState` dict for staleness tracking across tool calls |
| `tools/_edit.py` | `apply_edit()`, uniqueness check |
