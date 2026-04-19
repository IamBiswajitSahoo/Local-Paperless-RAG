"""Shared vault path utilities for all tool modules."""

import logging
import os
from datetime import date
from pathlib import Path

logger = logging.getLogger(__name__)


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


def append_vault_log(
    paperless_id: int,
    operation: str,
    slug: str,
    page_count: int,
) -> None:
    """Append an entry to wiki/log.md."""
    vault = get_vault_root()
    log_path = vault / "wiki" / "log.md"
    log_path.parent.mkdir(parents=True, exist_ok=True)

    if not log_path.exists():
        log_path.write_text(
            "| Date | Source | Operation | Details |\n"
            "| --- | --- | --- | --- |\n",
            encoding="utf-8",
        )

    line = (
        f"| {date.today().isoformat()} | paperless:{paperless_id} "
        f"| {operation} | {slug}, {page_count} pages |\n"
    )
    with log_path.open("a", encoding="utf-8") as f:
        f.write(line)
    logger.info("Vault log: %s %s (paperless:%d)", operation, slug, paperless_id)
