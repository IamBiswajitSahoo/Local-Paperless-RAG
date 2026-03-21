import os

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

_dsn = os.getenv("POSTGRES_DSN", "postgresql+asyncpg://rag:secret@postgres:5432/ragdb")

engine = create_async_engine(_dsn, pool_size=5, max_overflow=10)
async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def get_session() -> AsyncSession:
    async with async_session() as session:
        yield session


async def run_migrations() -> None:
    """Execute the initial SQL migration against the database."""
    from pathlib import Path

    migration_file = Path(__file__).parent / "migrations" / "001_initial.sql"
    sql = migration_file.read_text()

    async with engine.begin() as conn:
        await conn.exec_driver_sql(sql)
