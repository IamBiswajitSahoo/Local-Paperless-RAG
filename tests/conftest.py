"""Shared fixtures for agent tool tests."""

import os

import pytest
import pytest_asyncio
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


# ── Vault fixtures ─────────────────────────────────────────────────


@pytest.fixture
def vault_dir(tmp_path):
    """Create a temporary vault directory and set VAULT_ROOT."""
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "raw").mkdir()
    (vault / "wiki").mkdir()
    (vault / "wiki" / "documents").mkdir()
    os.environ["VAULT_ROOT"] = str(vault)
    yield vault
    os.environ.pop("VAULT_ROOT", None)


@pytest.fixture
def sample_file(vault_dir):
    """Create a sample markdown file in the vault."""
    f = vault_dir / "wiki" / "documents" / "test-doc.md"
    f.write_text(
        "---\ntitle: Test Doc\ntags: [test]\n---\n\nLine 1\nLine 2\nLine 3\nLine 4\nLine 5\n",
        encoding="utf-8",
    )
    return f


# ── Database fixtures ──────────────────────────────────────────────


TEST_POSTGRES_DSN = os.getenv(
    "TEST_POSTGRES_DSN",
    "postgresql+asyncpg://rag_test:test_secret@localhost:5433/ragdb_test",
)


@pytest.fixture(scope="session")
def _db_engine():
    """Create a single engine for the entire test session."""
    engine = create_async_engine(TEST_POSTGRES_DSN, pool_size=2)
    yield engine


@pytest_asyncio.fixture(scope="session")
async def _db_migrated(_db_engine):
    """Run migrations once per test session, then tear down the table."""
    migration_file = Path(__file__).parent.parent / "pipelines" / "store" / "migrations" / "001_initial.sql"
    sql = migration_file.read_text()

    lines = [line for line in sql.splitlines() if not line.strip().startswith("--")]
    cleaned = "\n".join(lines)
    statements = [s.strip() for s in cleaned.split(";") if s.strip()]

    async with _db_engine.begin() as conn:
        await conn.exec_driver_sql("DROP TABLE IF EXISTS wiki_index CASCADE")
        for stmt in statements:
            await conn.exec_driver_sql(stmt)

    yield _db_engine

    async with _db_engine.begin() as conn:
        await conn.exec_driver_sql("DROP TABLE IF EXISTS wiki_index CASCADE")
    await _db_engine.dispose()


@pytest_asyncio.fixture
async def db_session(_db_migrated):
    """Provide an AsyncSession that rolls back after each test."""
    session_factory = async_sessionmaker(
        _db_migrated, class_=AsyncSession, expire_on_commit=False,
    )
    async with session_factory() as session:
        yield session
        await session.rollback()


@pytest_asyncio.fixture
async def clean_db(db_session):
    """Truncate wiki_index before each test that needs a clean slate."""
    await db_session.execute(text("TRUNCATE wiki_index"))
    await db_session.commit()
    return db_session
