"""Run database migrations to create pgvector tables.

Usage: uv run python scripts/run_migrations.py
"""

import asyncio
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

# Add pipelines/ to path so store imports work
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipelines"))

from store.db import run_migrations


async def main() -> None:
    print("Running migrations...")
    await run_migrations()
    print("Migrations complete.")


if __name__ == "__main__":
    asyncio.run(main())
