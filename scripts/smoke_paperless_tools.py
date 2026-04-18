"""Smoke test for Phase 5D paperless tools against a live server.

Usage:
    uv run python scripts/smoke_paperless_tools.py [query] [paperless_id]

Examples:
    uv run python scripts/smoke_paperless_tools.py "aadhaar"
    uv run python scripts/smoke_paperless_tools.py "aadhaar" 42
    uv run python scripts/smoke_paperless_tools.py "" 42        # skip search, download only
"""

import asyncio
import importlib.util
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env")

# ── Load modules by file path (avoid v1 agent/__init__.py chain) ──

_root = Path(__file__).parent.parent
_tools_dir = _root / "pipelines" / "agent" / "tools"
_paperless_dir = _root / "pipelines" / "paperless"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


_load_module("pipelines.agent.tools._vault", _tools_dir / "_vault.py")
_load_module("pipelines.agent.tools._state", _tools_dir / "_state.py")
_load_module("pipelines.paperless.models", _paperless_dir / "models.py")
_load_module("pipelines.paperless.client", _paperless_dir / "client.py")
_pt = _load_module(
    "pipelines.agent.tools.paperless_tools", _tools_dir / "paperless_tools.py"
)

SearchPaperless = _pt.SearchPaperless
DownloadPaperless = _pt.DownloadPaperless


def pp(label: str, data: dict):
    print(f"\n{'─' * 60}")
    print(f"  {label}")
    print(f"{'─' * 60}")
    print(json.dumps(data, indent=2, default=str))


async def main():
    query = sys.argv[1] if len(sys.argv) > 1 else "aadhaar"
    download_id = int(sys.argv[2]) if len(sys.argv) > 2 else None

    if query.strip():
        print(f"SearchPaperless(query={query!r}) ...")
        result = await SearchPaperless.ainvoke({"query": query, "limit": 5})
        pp("SearchPaperless results", result)

        if not download_id and result["count"] > 0:
            download_id = result["results"][0]["id"]
            print(f"\nAuto-selected first hit: paperless_id={download_id}")

    if download_id:
        print(f"\nDownloadPaperless(paperless_id={download_id}) ...")
        result = await DownloadPaperless.ainvoke({"paperless_id": download_id})
        pp("DownloadPaperless result", result)

        vault_root = Path(os.environ["VAULT_ROOT"])
        pdf_path = vault_root / result["raw_path"]
        size = pdf_path.stat().st_size if pdf_path.exists() else 0
        print(f"\nPDF on disk: {pdf_path} ({size:,} bytes)")
    elif not query.strip():
        print("Nothing to do — provide a query or paperless_id.")


if __name__ == "__main__":
    asyncio.run(main())
