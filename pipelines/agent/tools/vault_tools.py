"""Phase 5B — Vault tools: ReadFrontmatter, WriteFrontmatter.

Domain-specific YAML frontmatter operations for context-window conservation.
The agent reads frontmatter to decide relevance before loading full document bodies.
All paths are scoped to $VAULT_ROOT.
"""

from pathlib import Path

import yaml
from langchain_core.tools import tool

from ._state import ReadState
from ._vault import to_vault_relative, validate_vault_path

_read_state = ReadState()

_FM_DELIMITER = "---"


# ── Frontmatter helpers ───────────────────────────────────────────


def _parse_frontmatter(text: str) -> tuple[dict, str]:
    """Split text into (frontmatter_dict, body).

    Expects the standard YAML frontmatter format:
        ---
        key: value
        ---
        body content here

    Returns ({}, full_text) if no valid frontmatter block is found.
    """
    stripped = text.lstrip("\n")
    if not stripped.startswith(_FM_DELIMITER):
        return {}, text

    after_open = stripped[len(_FM_DELIMITER):]
    if not after_open.startswith("\n"):
        return {}, text

    close_idx = after_open.find(f"\n{_FM_DELIMITER}", 1)
    if close_idx < 0:
        return {}, text

    yaml_block = after_open[1:close_idx + 1]
    rest_start = close_idx + 1 + len(_FM_DELIMITER)
    rest = after_open[rest_start:]

    try:
        parsed = yaml.safe_load(yaml_block)
    except yaml.YAMLError:
        return {}, text

    if not isinstance(parsed, dict):
        return {}, text

    return parsed, rest


def _serialize_frontmatter(fm: dict) -> str:
    """Render a dict as a YAML frontmatter block (with delimiters)."""
    dumped = yaml.dump(
        fm, default_flow_style=False, sort_keys=False, allow_unicode=True,
    )
    return f"---\n{dumped}---"


def _get_mtime(path: Path) -> float:
    return path.stat().st_mtime


# ── ReadFrontmatter ───────────────────────────────────────────────


@tool
async def ReadFrontmatter(file_path: str) -> dict:
    """Read only the YAML frontmatter from a vault file.

    Cheaper than reading the full file — use this to check metadata
    (paperless_id, doc_type, tags, summary) before deciding to load the body.

    Args:
        file_path: Path relative to vault root (or absolute inside vault).

    Returns:
        Dict with frontmatter (parsed YAML dict), has_body (bool), and path.
        Returns empty frontmatter dict if the file has no frontmatter block.
    """
    abs_path = validate_vault_path(file_path)

    if not abs_path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")
    if not abs_path.is_file():
        raise ValueError(f"Not a file: {file_path}")

    raw = abs_path.read_text(encoding="utf-8")
    fm, body = _parse_frontmatter(raw)

    mtime = _get_mtime(abs_path)
    _read_state.record(str(abs_path), mtime)

    return {
        "frontmatter": fm,
        "has_body": bool(body.strip()),
        "path": to_vault_relative(abs_path),
    }


# ── WriteFrontmatter ──────────────────────────────────────────────


@tool
async def WriteFrontmatter(file_path: str, frontmatter: dict) -> dict:
    """Write or replace YAML frontmatter on a vault file, preserving the body.

    If the file exists, its body is preserved and only the frontmatter block
    is replaced. If the file is new, it is created with frontmatter and an
    empty body. Existing files must have been read (via Read or ReadFrontmatter)
    before writing (staleness guard).

    Args:
        file_path: Path relative to vault root.
        frontmatter: Dict of YAML frontmatter keys to write.

    Returns:
        Dict with success (bool), path (vault-relative), and type
        ('create' or 'update').
    """
    abs_path = validate_vault_path(file_path)
    is_update = abs_path.exists()

    if is_update:
        entry = _read_state.get(str(abs_path))
        if not entry:
            raise ValueError(
                "File has not been read yet. Read it first before writing."
            )
        current_mtime = _get_mtime(abs_path)
        if current_mtime > entry.mtime:
            raise ValueError(
                "File was modified since last read. Read it again before writing."
            )

        raw = abs_path.read_text(encoding="utf-8")
        _, body = _parse_frontmatter(raw)
    else:
        body = "\n"

    new_content = _serialize_frontmatter(frontmatter) + body

    abs_path.parent.mkdir(parents=True, exist_ok=True)
    abs_path.write_text(new_content, encoding="utf-8")

    _read_state.record(str(abs_path), _get_mtime(abs_path))
    return {
        "success": True,
        "path": to_vault_relative(abs_path),
        "type": "update" if is_update else "create",
    }
