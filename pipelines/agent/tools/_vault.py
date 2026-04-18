"""Shared vault path utilities for all tool modules."""

import os
from pathlib import Path


def get_vault_root() -> Path:
    raw = os.environ.get("VAULT_ROOT", "")
    if not raw:
        raise RuntimeError("VAULT_ROOT environment variable is not set")
    return Path(raw).resolve()


def validate_vault_path(path: str) -> Path:
    """Resolve *path* to an absolute path inside the vault, or raise ValueError.

    Accepts both relative (interpreted from vault root) and absolute paths.
    Rejects symlink escapes and ``..`` traversal outside the vault boundary.
    """
    vault = get_vault_root()
    candidate = Path(path)
    resolved = (vault / candidate).resolve() if not candidate.is_absolute() else candidate.resolve()
    if not resolved.is_relative_to(vault):
        raise ValueError(f"Path escapes vault boundary: {path}")
    return resolved


def to_vault_relative(abs_path: Path) -> str:
    """Return a vault-relative POSIX string for display/storage."""
    return str(abs_path.relative_to(get_vault_root()))
