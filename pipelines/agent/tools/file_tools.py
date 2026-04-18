"""Phase 5A — File tools: Read, Write, Edit, Glob, Grep.

All paths are scoped to $VAULT_ROOT. Tools return structured dicts.
Read/Write/Edit share a ReadState for staleness guards.
"""

import asyncio
import fnmatch
import re
import shutil
import subprocess
from pathlib import Path

from langchain_core.tools import tool

from ._edit import apply_edit, count_matches, find_actual_string
from ._state import ReadState
from ._vault import get_vault_root, to_vault_relative, validate_vault_path

_read_state = ReadState()

MAX_READ_LINES = 2000
MAX_GLOB_RESULTS = 100
MAX_GREP_LINES = 250


def _add_line_numbers(text: str, start: int = 1) -> str:
    lines = text.split("\n")
    return "\n".join(f"{start + i}\t{line}" for i, line in enumerate(lines))


def _get_mtime(path: Path) -> float:
    return path.stat().st_mtime


# ── Read ────────────────────────────────────────────────────────


@tool
async def Read(
    file_path: str,
    offset: int | None = None,
    limit: int | None = None,
) -> dict:
    """Read a file from the vault.

    Args:
        file_path: Path relative to vault root (or absolute inside vault).
        offset: 1-based line number to start reading from.
        limit: Maximum number of lines to read.

    Returns:
        Dict with content (line-numbered), line_count, total_lines, start_line.
    """
    abs_path = validate_vault_path(file_path)

    if not abs_path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")
    if not abs_path.is_file():
        raise ValueError(f"Not a file: {file_path}")

    raw = abs_path.read_text(encoding="utf-8")
    all_lines = raw.split("\n")
    total_lines = len(all_lines)

    start = max((offset or 1) - 1, 0)
    end = start + (limit or MAX_READ_LINES)
    selected = all_lines[start:end]
    content = "\n".join(selected)

    mtime = _get_mtime(abs_path)
    _read_state.record(str(abs_path), mtime, offset=offset, limit=limit)

    return {
        "content": _add_line_numbers(content, start + 1),
        "line_count": len(selected),
        "total_lines": total_lines,
        "start_line": start + 1,
    }


# ── Write ───────────────────────────────────────────────────────


@tool
async def Write(file_path: str, content: str) -> dict:
    """Write (create or overwrite) a file in the vault.

    The file must have been Read first if it already exists (staleness guard).

    Args:
        file_path: Path relative to vault root.
        content: Full file content to write.

    Returns:
        Dict with success, path, and type (create or update).
    """
    abs_path = validate_vault_path(file_path)
    is_update = abs_path.exists()

    if is_update:
        entry = _read_state.get(str(abs_path))
        if not entry:
            raise ValueError("File has not been read yet. Read it first before writing.")
        current_mtime = _get_mtime(abs_path)
        if current_mtime > entry.mtime:
            raise ValueError("File was modified since last read. Read it again before writing.")

    abs_path.parent.mkdir(parents=True, exist_ok=True)
    abs_path.write_text(content, encoding="utf-8")

    _read_state.record(str(abs_path), _get_mtime(abs_path))
    return {
        "success": True,
        "path": to_vault_relative(abs_path),
        "type": "update" if is_update else "create",
    }


# ── Edit ────────────────────────────────────────────────────────


@tool
async def Edit(
    file_path: str,
    old_string: str,
    new_string: str,
    replace_all: bool = False,
) -> dict:
    """Replace a string in a vault file.

    The file must have been Read first. old_string must be unique unless
    replace_all is True.

    Args:
        file_path: Path relative to vault root.
        old_string: Exact text to find and replace.
        new_string: Replacement text (must differ from old_string).
        replace_all: If True, replace all occurrences. Default False.

    Returns:
        Dict with success bool.
    """
    abs_path = validate_vault_path(file_path)

    if old_string == new_string:
        raise ValueError("old_string and new_string are identical — nothing to change.")

    if not abs_path.exists():
        if old_string == "":
            abs_path.parent.mkdir(parents=True, exist_ok=True)
            abs_path.write_text(new_string, encoding="utf-8")
            _read_state.record(str(abs_path), _get_mtime(abs_path))
            return {"success": True}
        raise FileNotFoundError(f"File not found: {file_path}")

    entry = _read_state.get(str(abs_path))
    if not entry:
        raise ValueError("File has not been read yet. Read it first before editing.")

    current_mtime = _get_mtime(abs_path)
    if current_mtime > entry.mtime:
        raise ValueError("File was modified since last read. Read it again before editing.")

    content = abs_path.read_text(encoding="utf-8")

    actual = find_actual_string(content, old_string)
    if not actual:
        raise ValueError(f"old_string not found in file.\nSearched for: {old_string[:200]}")

    matches = count_matches(content, actual)
    if matches > 1 and not replace_all:
        raise ValueError(
            f"Found {matches} occurrences of old_string but replace_all is False. "
            "Provide more context to uniquely identify the target, or set replace_all=True."
        )

    updated = apply_edit(content, actual, new_string, replace_all)
    if updated == content:
        raise ValueError("Edit produced no change.")

    abs_path.write_text(updated, encoding="utf-8")
    _read_state.record(str(abs_path), _get_mtime(abs_path))
    return {"success": True}


# ── Glob ────────────────────────────────────────────────────────


@tool
async def Glob(pattern: str, path: str | None = None) -> dict:
    """Find files in the vault matching a glob pattern.

    Args:
        pattern: Glob pattern (e.g. '**/*.md', 'wiki/documents/*.md').
        path: Subdirectory to search in (relative to vault root). Defaults to vault root.

    Returns:
        Dict with filenames list, num_files count, and truncated flag.
    """
    vault = get_vault_root()
    base = validate_vault_path(path) if path else vault

    if not base.is_dir():
        raise ValueError(f"Not a directory: {path}")

    matches = sorted(base.glob(pattern), key=lambda p: p.stat().st_mtime, reverse=True)
    files = [to_vault_relative(p) for p in matches if p.is_file()]

    truncated = len(files) > MAX_GLOB_RESULTS
    files = files[:MAX_GLOB_RESULTS]

    return {
        "filenames": files,
        "num_files": len(files),
        "truncated": truncated,
    }


# ── Grep ────────────────────────────────────────────────────────


@tool
async def Grep(
    pattern: str,
    path: str | None = None,
    glob: str | None = None,
    output_mode: str = "files_with_matches",
    case_insensitive: bool = False,
    context_lines: int | None = None,
    head_limit: int | None = None,
) -> dict:
    """Search file contents in the vault using ripgrep.

    Args:
        pattern: Regex pattern to search for.
        path: File or directory to search (relative to vault root). Defaults to vault root.
        glob: Glob filter for files (e.g. '*.md').
        output_mode: 'files_with_matches' (default), 'content', or 'count'.
        case_insensitive: Case-insensitive search.
        context_lines: Lines of context around each match (content mode only).
        head_limit: Max results to return. Default 250.

    Returns:
        Dict with mode-specific results: filenames, content, or counts.
    """
    vault = get_vault_root()
    base = validate_vault_path(path) if path else vault
    limit = head_limit if head_limit is not None else MAX_GREP_LINES

    if shutil.which("rg"):
        return await _grep_ripgrep(pattern, base, vault, glob, output_mode, case_insensitive, context_lines, limit)
    return _grep_python(pattern, base, vault, glob, output_mode, case_insensitive, limit)


async def _grep_ripgrep(
    pattern: str, base: Path, vault: Path, glob_filter: str | None,
    output_mode: str, case_insensitive: bool, context_lines: int | None, limit: int,
) -> dict:
    args = ["rg", "--hidden", "--max-columns", "500", "--glob", "!.git"]
    if case_insensitive:
        args.append("-i")
    if output_mode == "files_with_matches":
        args.append("-l")
    elif output_mode == "count":
        args.append("-c")
    elif output_mode == "content":
        args.append("-n")
        if context_lines is not None:
            args.extend(["-C", str(context_lines)])
    if glob_filter:
        args.extend(["--glob", glob_filter])
    args.extend([pattern, str(base)])

    proc = await asyncio.create_subprocess_exec(
        *args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    stdout_bytes, _ = await proc.communicate()
    raw_lines = stdout_bytes.decode("utf-8", errors="replace").splitlines()
    return _format_grep_output(raw_lines, vault, output_mode, limit)


def _grep_python(
    pattern: str, base: Path, vault: Path, glob_filter: str | None,
    output_mode: str, case_insensitive: bool, limit: int,
) -> dict:
    """Pure-Python fallback when ripgrep is not installed."""
    flags = re.IGNORECASE if case_insensitive else 0
    regex = re.compile(pattern, flags)

    files = sorted(base.rglob("*"), key=lambda p: p.stat().st_mtime, reverse=True) if base.is_dir() else [base]
    files = [f for f in files if f.is_file() and f.name != ".git"]
    if glob_filter:
        files = [f for f in files if fnmatch.fnmatch(f.name, glob_filter)]

    match_files: list[str] = []
    content_lines: list[str] = []
    total_matches = 0

    for fpath in files:
        try:
            text = fpath.read_text(encoding="utf-8", errors="replace")
        except (OSError, UnicodeDecodeError):
            continue
        rel = to_vault_relative(fpath)
        file_matches = 0
        for lineno, line in enumerate(text.splitlines(), 1):
            if regex.search(line):
                file_matches += 1
                if output_mode == "content":
                    content_lines.append(f"{rel}:{lineno}:{line}")
        if file_matches:
            match_files.append(rel)
            total_matches += file_matches

    return _format_grep_result(match_files, content_lines, total_matches, output_mode, limit)


def _format_grep_output(raw_lines: list[str], vault: Path, output_mode: str, limit: int) -> dict:
    vault_str = str(vault)

    def relativize(line: str) -> str:
        if line.startswith(vault_str):
            return line[len(vault_str):].lstrip("/")
        return line

    if output_mode == "files_with_matches":
        files = [relativize(l) for l in raw_lines if l.strip()]
        truncated = len(files) > limit
        return {"filenames": files[:limit], "num_files": min(len(files), limit), "truncated": truncated}

    if output_mode == "count":
        lines = [relativize(l) for l in raw_lines if l.strip()]
        total_matches = 0
        file_count = 0
        for line in lines:
            colon = line.rfind(":")
            if colon > 0:
                try:
                    total_matches += int(line[colon + 1:])
                    file_count += 1
                except ValueError:
                    pass
        truncated = len(lines) > limit
        return {"content": "\n".join(lines[:limit]), "num_files": file_count, "num_matches": total_matches, "truncated": truncated}

    lines = [relativize(l) for l in raw_lines]
    truncated = len(lines) > limit
    return {"content": "\n".join(lines[:limit]), "num_lines": min(len(lines), limit), "truncated": truncated}


def _format_grep_result(match_files: list[str], content_lines: list[str], total_matches: int, output_mode: str, limit: int) -> dict:
    if output_mode == "files_with_matches":
        truncated = len(match_files) > limit
        return {"filenames": match_files[:limit], "num_files": min(len(match_files), limit), "truncated": truncated}
    if output_mode == "count":
        count_lines = [f"{f}:{content_lines.count(f)}" for f in match_files]  # approximate
        return {"content": "\n".join(f"{f}:{total_matches}" for f in match_files[:limit]), "num_files": len(match_files), "num_matches": total_matches, "truncated": len(match_files) > limit}
    truncated = len(content_lines) > limit
    return {"content": "\n".join(content_lines[:limit]), "num_lines": min(len(content_lines), limit), "truncated": truncated}
