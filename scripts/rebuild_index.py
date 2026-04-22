"""Rebuild the wiki_index DB table from vault wiki document frontmatter.

Scans vault/wiki/documents/*.md, extracts YAML frontmatter, and upserts
each entry into Postgres. This makes the DB a rebuildable cache — the
vault files (frontmatter + index.md) are the source of truth.

Usage: uv run python scripts/rebuild_index.py [--dry-run]
"""

import asyncio
import sys
from pathlib import Path

import yaml
from dotenv import load_dotenv

load_dotenv()

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipelines"))

BOLD = "\033[1m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
RED = "\033[31m"
DIM = "\033[2m"
RESET = "\033[0m"


def _parse_frontmatter(path: Path) -> dict | None:
    """Extract YAML frontmatter from a markdown file."""
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return None
    end = text.find("---", 3)
    if end == -1:
        return None
    try:
        return yaml.safe_load(text[3:end])
    except yaml.YAMLError:
        return None


def _collect_documents(vault_root: Path) -> list[dict]:
    """Scan vault wiki documents and collect frontmatter entries."""
    docs_dir = vault_root / "wiki" / "documents"
    if not docs_dir.exists():
        print(f"{RED}No documents directory at {docs_dir}{RESET}")
        return []

    entries = []
    for md_file in sorted(docs_dir.glob("*.md")):
        fm = _parse_frontmatter(md_file)
        if not fm:
            print(f"  {YELLOW}skip{RESET} {md_file.name} (no frontmatter)")
            continue

        paperless_id = fm.get("paperless_id")
        if paperless_id is None:
            print(f"  {YELLOW}skip{RESET} {md_file.name} (no paperless_id)")
            continue

        slug = md_file.stem
        wiki_path = f"wiki/documents/{md_file.name}"

        entries.append({
            "paperless_id": int(paperless_id),
            "slug": slug,
            "title": fm.get("title", slug.replace("-", " ").title()),
            "raw_path": fm.get("raw_path", f"raw/{paperless_id}-{slug}.pdf"),
            "doc_type": fm.get("doc_type"),
            "correspondent": fm.get("correspondent"),
            "tags": fm.get("tags"),
            "entity": fm.get("entity"),
            "wiki_path": wiki_path,
            "page_count": fm.get("page_count"),
            "paperless_modified": fm.get("paperless_modified"),
        })

    return entries


async def _rebuild(dry_run: bool = False) -> None:
    import os

    from store.db import async_session, run_migrations
    from store.document_store import DocumentStore

    vault_root = Path(os.environ.get("VAULT_ROOT", "./vault")).resolve()
    print(f"{BOLD}Vault root:{RESET} {vault_root}")
    print(f"{BOLD}Scanning:{RESET} {vault_root / 'wiki' / 'documents' / '*.md'}\n")

    entries = _collect_documents(vault_root)
    if not entries:
        print(f"\n{RED}No documents found to index.{RESET}")
        return

    print(f"\n{BOLD}Found {len(entries)} documents{RESET}")

    if dry_run:
        print(f"\n{YELLOW}Dry run — no DB changes.{RESET}")
        for e in entries:
            print(f"  {e['paperless_id']:>5}  {e['slug']}")
        return

    await run_migrations()

    inserted = 0
    updated = 0

    async with async_session() as session:
        store = DocumentStore(session)
        for e in entries:
            modified_dt = None
            if e["paperless_modified"]:
                from datetime import datetime
                if isinstance(e["paperless_modified"], str):
                    modified_dt = datetime.fromisoformat(e["paperless_modified"])
                elif isinstance(e["paperless_modified"], datetime):
                    modified_dt = e["paperless_modified"]

            action = await store.upsert_index(
                paperless_id=e["paperless_id"],
                slug=e["slug"],
                title=e["title"],
                raw_path=e["raw_path"],
                doc_type=e["doc_type"],
                correspondent=e["correspondent"],
                tags=e["tags"],
                entity=e["entity"],
                wiki_path=e["wiki_path"],
                page_count=e["page_count"],
                paperless_modified=modified_dt,
            )

            symbol = f"{GREEN}+{RESET}" if action == "insert" else f"{YELLOW}~{RESET}"
            print(f"  {symbol} {e['paperless_id']:>5}  {e['slug']}  ({action})")

            if action == "insert":
                inserted += 1
            else:
                updated += 1

    print(f"\n{BOLD}Done:{RESET} {inserted} inserted, {updated} updated")


if __name__ == "__main__":
    dry_run = "--dry-run" in sys.argv
    asyncio.run(_rebuild(dry_run=dry_run))
